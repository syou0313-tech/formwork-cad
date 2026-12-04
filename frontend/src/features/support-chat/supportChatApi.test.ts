/**
 * 案内のチャットの通信と決まり（2026-12-04）
 *
 * 固定する仕様:
 *   - text/event-stream を fetch の本文から読む。行末が \r\n でも、塊がどこで切れても、接続を保つ合図が挟まっても読める
 *   - 404 は「使えない」、done も error も無く終わったら「通信が切れた」
 *   - 401 は既存の更新の道（共有クライアントの /api/auth/me）を 1 回通してから送り直す
 *   - 画面の状態（context）は path と URL の案件番号から作る
 */
import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ apiGet: vi.fn() }));
vi.mock('@/services/api', () => ({ API_URL: '', api: { get: mocks.apiGet } }));

import { checkSupportChatAvailable, streamSupportChat } from './supportChatApi';
import { buildContext, isPublicPath, settle, toRequestMessages } from './supportChatModel';

const encoder = new TextEncoder();
const fetchMock = vi.fn();
const BODY = { messages: [{ role: 'user' as const, content: '図面はどこから取り込みますか' }], context: buildContext('/projects') };

/** 文字の塊を、渡した切れ目のまま流す答え */
function streamOf(chunks: string[], status = 200): Response {
    const body = new ReadableStream<Uint8Array>({
        start(controller) {
            for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
            controller.close();
        },
    });
    return new Response(body, { status, headers: { 'Content-Type': 'text/event-stream' } });
}

async function run(response: Response) {
    fetchMock.mockResolvedValueOnce(response);
    const deltas: string[] = [];
    const end = await streamSupportChat(BODY, text => deltas.push(text));
    return { deltas, end };
}

beforeEach(() => {
    fetchMock.mockReset();
    mocks.apiGet.mockReset();
    vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => vi.unstubAllGlobals());

describe('答えの読み取り', () => {
    it('delta を届いた順に渡し、done で終わる', async () => {
        const { deltas, end } = await run(streamOf([
            'event: delta\ndata: {"text": "左の欄の"}\n\n',
            'event: delta\ndata: {"text": "\\u300c\\u56f3\\u9762\\u300d"}\n\nevent: done\ndata: {"usage": {"input_tokens": 1, "output_tokens": 2}}\n\n',
        ]));
        expect(deltas).toEqual(['左の欄の', '「図面」']);
        expect(end).toEqual({ type: 'done' });
        const [url, init] = fetchMock.mock.calls[0];
        expect(url).toBe('/api/support/chat');
        expect(init).toMatchObject({ method: 'POST', credentials: 'include' });
        expect(JSON.parse(init.body)).toEqual(BODY);
    });

    it('行末が \\r\\n で、塊が \\r と \\n の間や文字の途中で切れても読める。接続を保つ合図は読み飛ばす', async () => {
        const text = ': ping - 2026-12-04 01:02:03\r\n\r\n'
            + 'event: delta\r\ndata: {"text": "型枠"}\r\n\r\n'
            + 'event: delta\r\ndata: {"text": "の面積"}\r\n\r\n'
            + 'event: done\r\ndata: {"usage": {}}\r\n\r\n';
        // 1 バイトずつ流す（日本語の 1 文字も、\r\n も途中で切れる）
        const bytes = encoder.encode(text);
        const body = new ReadableStream<Uint8Array>({
            start(controller) {
                for (const byte of bytes) controller.enqueue(new Uint8Array([byte]));
                controller.close();
            },
        });
        const { deltas, end } = await run(new Response(body, { status: 200 }));
        expect(deltas).toEqual(['型枠', 'の面積']);
        expect(end).toEqual({ type: 'done' });
    });

    it('error は message を持って終わる（後ろの出来事は読まない）', async () => {
        const { deltas, end } = await run(streamOf([
            'event: error\ndata: {"code": "upstream", "message": "AI が答えを返せませんでした。少し待ってからもう一度送ってください。"}\n\n'
            + 'event: delta\ndata: {"text": "読まれない"}\n\n',
        ]));
        expect(deltas).toEqual([]);
        expect(end).toEqual({ type: 'error', message: 'AI が答えを返せませんでした。少し待ってからもう一度送ってください。' });
    });

    it('done も error も無く終わったら、通信が切れた扱い', async () => {
        const { deltas, end } = await run(streamOf(['event: delta\ndata: {"text": "左の欄の"}\n\n']));
        expect(deltas).toEqual(['左の欄の']);
        expect(end).toEqual({ type: 'disconnected' });
    });

    it('つながらない時は通信が切れた扱い、止めた時は止めた扱い', async () => {
        fetchMock.mockRejectedValueOnce(new TypeError('Failed to fetch'));
        expect(await streamSupportChat(BODY, () => {})).toEqual({ type: 'disconnected' });

        const controller = new AbortController();
        fetchMock.mockImplementationOnce(async () => {
            controller.abort();
            throw new DOMException('aborted', 'AbortError');
        });
        expect(await streamSupportChat(BODY, () => {}, controller.signal)).toEqual({ type: 'aborted' });
    });

    it('404 は「使えない」。ほかの失敗は、サーバーの日本語か決まった文言を返す', async () => {
        expect((await run(new Response('{"detail":"案内のチャットは使えません"}', { status: 404 }))).end)
            .toEqual({ type: 'unavailable' });
        expect((await run(new Response(
            '{"detail":[{"msg":"Value error, 最後は利用者の発言にしてください"}]}', { status: 422 }))).end)
            .toEqual({ type: 'error', message: 'Value error, 最後は利用者の発言にしてください' });
        expect((await run(new Response('<html>Bad Gateway</html>', { status: 502 }))).end)
            .toEqual({ type: 'error', message: '通信が切れました。もう一度送ってください' });
    });
});

describe('ログインの期限切れ（401）', () => {
    it('既存の更新の道を 1 回通してから送り直す', async () => {
        fetchMock.mockResolvedValueOnce(new Response('{"detail":"Not authenticated"}', { status: 401 }));
        mocks.apiGet.mockResolvedValueOnce({ data: { id: 'user-1' } });
        const { deltas, end } = await run(streamOf(['event: delta\ndata: {"text": "はい"}\n\nevent: done\ndata: {}\n\n']));
        expect(mocks.apiGet).toHaveBeenCalledWith('/api/auth/me');
        expect(fetchMock).toHaveBeenCalledTimes(2);
        expect(deltas).toEqual(['はい']);
        expect(end).toEqual({ type: 'done' });
    });

    it('更新できなければ送り直さない（ログイン画面への案内は共有クライアントが行う）', async () => {
        mocks.apiGet.mockRejectedValueOnce(new Error('401'));
        const { end } = await run(new Response('{"detail":"Not authenticated"}', { status: 401 }));
        expect(fetchMock).toHaveBeenCalledTimes(1);
        expect(end).toEqual({ type: 'error', message: '通信が切れました。もう一度送ってください' });
    });
});

describe('使えるかの確かめ', () => {
    it('会話が空の要求を送り、422 は「使える」、404 は「切ってある」、401・サーバーの失敗・通信の失敗は「分からない」', async () => {
        const context = buildContext('/projects');
        fetchMock.mockResolvedValueOnce(new Response('{}', { status: 422 }));
        expect(await checkSupportChatAvailable(context)).toBe('on');
        expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ messages: [], context });

        fetchMock.mockResolvedValueOnce(new Response('{}', { status: 404 }));
        expect(await checkSupportChatAvailable(context)).toBe('off');
        fetchMock.mockResolvedValueOnce(new Response('{}', { status: 500 }));
        expect(await checkSupportChatAvailable(context)).toBe('unknown');
        fetchMock.mockRejectedValueOnce(new TypeError('Failed to fetch'));
        expect(await checkSupportChatAvailable(context)).toBe('unknown');

        mocks.apiGet.mockRejectedValueOnce(new Error('401'));
        fetchMock.mockResolvedValueOnce(new Response('{}', { status: 401 }));
        expect(await checkSupportChatAvailable(context)).toBe('unknown');
    });
});

describe('画面の状態と会話の決まり', () => {
    it('path と URL の案件番号から context を作る（案件番号は UUID の形だけ）', () => {
        const id = '0f8fad5b-d9cb-469f-a165-70867728950e';
        expect(buildContext('/projects')).toEqual({ path: '/projects', project_id: null, screen: '案件の一覧' });
        expect(buildContext(`/projects/${id}`)).toEqual({ path: `/projects/${id}`, project_id: id, screen: '案件の作業画面' });
        expect(buildContext(`/projects/${id}/review`)).toEqual({ path: `/projects/${id}/review`, project_id: id, screen: '読取確認' });
        expect(buildContext('/projects/not-a-uuid')).toEqual({ path: '/projects/not-a-uuid', project_id: null, screen: '案件の作業画面' });
        expect(buildContext('/settings/users')).toEqual({ path: '/settings/users', project_id: null, screen: 'ユーザー管理' });
        expect(buildContext('/dev/independent-review')).toEqual({ path: '/dev/independent-review', project_id: null });
    });

    it('ログインせずに開ける画面を見分ける（middleware と同じ並び）', () => {
        for (const path of ['/', '/login', '/invite/token', '/terms', '/privacy']) expect(isPublicPath(path)).toBe(true);
        for (const path of ['/projects', '/projects/abc', '/admin', '/settings/users']) expect(isPublicPath(path)).toBe(false);
    });

    it('サーバーへ送る会話から、誤りの知らせと空の吹き出しを除き、1 件 2,000 字に収める', () => {
        expect(toRequestMessages([
            { role: 'user', content: 'あ'.repeat(2100) },
            { role: 'assistant', content: '通信が切れました。もう一度送ってください', error: true },
            { role: 'assistant', content: '' },
            { role: 'user', content: 'もう一度' },
        ])).toEqual([
            { role: 'user', content: 'あ'.repeat(2000) },
            { role: 'user', content: 'もう一度' },
        ]);
    });

    it('答えが 1 文字も届かずに done で終わったら、通信が切れた扱いにする', () => {
        expect(settle([{ role: 'user', content: '質問' }, { role: 'assistant', content: '' }], { type: 'done' })).toEqual([
            { role: 'user', content: '質問' },
            { role: 'assistant', content: '通信が切れました。もう一度送ってください', error: true },
        ]);
    });
});
