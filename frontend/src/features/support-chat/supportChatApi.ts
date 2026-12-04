/**
 * 案内のチャットの通信（2026-12-04）
 *
 * `POST /api/support/chat` の答えは text/event-stream。POST なので EventSource は使えず、
 * fetch の本文を届いた順に読む。基底の URL と認証（cookie）の持たせ方は services/api.ts と同じ。
 */
import { messageFromErrorBody } from '@/constants/errorMessages';
import { API_URL, api } from '@/services/api';
import {
    DISCONNECTED_MESSAGE, type SupportChatContext, type SupportChatEnd,
} from './supportChatModel';

type RequestBody = {
    messages: { role: 'user' | 'assistant'; content: string }[];
    context: SupportChatContext;
};

function post(body: RequestBody, signal?: AbortSignal): Promise<Response> {
    return fetch(`${API_URL}/api/support/chat`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
        body: JSON.stringify(body),
        credentials: 'include',
        signal,
    });
}

/**
 * 401 はログインの期限切れ（60 分）のことがある。素の fetch は共有クライアントの自動更新を通らないので、
 * 共有クライアントで `/api/auth/me` を 1 回呼んで更新させてから送り直す。
 * 更新できなければ、共有クライアントが従来どおりログイン画面へ案内する。
 */
async function postWithRefresh(body: RequestBody, signal?: AbortSignal): Promise<Response> {
    const response = await post(body, signal);
    if (response.status !== 401) return response;
    try {
        await api.get('/api/auth/me');
    } catch {
        return response;
    }
    return post(body, signal);
}

/** on: 使える／off: 機能が切ってある（404）／unknown: 分からなかった（未ログイン・サーバーや通信の失敗） */
export type SupportChatAvailability = 'on' | 'off' | 'unknown';

/**
 * この環境で使えるか。会話が空の要求を送り、サーバーの断り方で見分ける（AI は呼ばれない）:
 * 機能が切ってあれば 404、未ログインなら 401、使えるなら「最後は利用者の発言に」の 422。
 */
export async function checkSupportChatAvailable(context: SupportChatContext): Promise<SupportChatAvailability> {
    try {
        const response = await postWithRefresh({ messages: [], context });
        void response.body?.cancel();
        if (response.status === 404) return 'off';
        return response.status === 401 || response.status >= 500 ? 'unknown' : 'on';
    } catch {
        return 'unknown';
    }
}

/** 本文を読み、出来事（event と data の組）ごとに渡す。false が返ったら読むのをやめる */
async function readEvents(
    body: ReadableStream<Uint8Array>,
    onEvent: (event: string, data: string) => boolean,
): Promise<void> {
    const reader = body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    for (;;) {
        const { done, value } = await reader.read();
        if (done) return;
        buffer += decoder.decode(value, { stream: true });
        // 行末は \n と \r\n のどちらも受ける。塊の切れ目が \r と \n の間に来た時は、\r を次の塊まで持ち越す
        const held = buffer.endsWith('\r') ? '\r' : '';
        const blocks = buffer.slice(0, buffer.length - held.length).replace(/\r\n?/g, '\n').split('\n\n');
        buffer = blocks.pop() + held;
        for (const block of blocks) {
            let event = 'message';
            const data: string[] = [];
            for (const line of block.split('\n')) {
                // 「:」で始まる行は接続を保つための合図（読み飛ばす）
                if (line.startsWith('event:')) event = line.slice(6).trim();
                else if (line.startsWith('data:')) data.push(line.slice(5).replace(/^ /, ''));
            }
            if (data.length > 0 && !onEvent(event, data.join('\n'))) {
                void reader.cancel();
                return;
            }
        }
    }
}

/** 会話を送り、届いた文字を onDelta へ渡す。終わり方を返す（例外は投げない） */
export async function streamSupportChat(
    body: RequestBody,
    onDelta: (text: string) => void,
    signal?: AbortSignal,
): Promise<SupportChatEnd> {
    try {
        const response = await postWithRefresh(body, signal);
        if (response.status === 404) return { type: 'unavailable' };
        if (!response.ok) {
            const data = await response.json().catch(() => null);
            return { type: 'error', message: messageFromErrorBody(response.status, data, DISCONNECTED_MESSAGE) };
        }
        if (!response.body) return { type: 'disconnected' };

        // done も error も届かずに本文が終わったら、通信が切れた扱い
        let end: SupportChatEnd = { type: 'disconnected' };
        await readEvents(response.body, (event, data) => {
            const parsed = JSON.parse(data);
            if (event === 'delta') {
                if (typeof parsed.text === 'string') onDelta(parsed.text);
                return true;
            }
            if (event === 'done') {
                end = { type: 'done' };
                return false;
            }
            if (event === 'error') {
                end = {
                    type: 'error',
                    message: typeof parsed.message === 'string' && parsed.message ? parsed.message : DISCONNECTED_MESSAGE,
                };
                return false;
            }
            return true;
        });
        return end;
    } catch {
        return signal?.aborted ? { type: 'aborted' } : { type: 'disconnected' };
    }
}
