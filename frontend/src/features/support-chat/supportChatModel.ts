/**
 * 案内のチャットの決まり（2026-12-04）: 出さない画面・画面の状態・吹き出しの並び・タブの中での保存。
 * 受け渡しの形は docs/verification/2026-12-04-support-chat/SPEC.md。
 */

export type SupportChatMessage = {
    role: 'user' | 'assistant';
    content: string;
    /** 誤りの知らせ（案内役の吹き出しとして出すが、サーバーへ送る会話には入れない） */
    error?: boolean;
};

export type SupportChatContext = { path: string; project_id: string | null; screen?: string };

/** 送信の終わり方 */
export type SupportChatEnd =
    | { type: 'done' }
    | { type: 'error'; message: string }
    | { type: 'unavailable' }
    | { type: 'disconnected' }
    | { type: 'aborted' };

export const DISCONNECTED_MESSAGE = '通信が切れました。もう一度送ってください';
export const UNAVAILABLE_MESSAGE = '案内のチャットは、いまは使えません。';
export const GREETING = '型枠積算CAD の使い方を、AI がご案内します。\n操作のしかたや、今の画面で次に何をすればよいかを聞いてください。数量や図面の中身にはお答えできません。';
export const EXAMPLE_QUESTIONS = [
    '図面はどこから取り込みますか',
    '質問の一覧はどこで答えますか',
    '帳票はどう出しますか',
];

/** 1 件の長さの上限（超えるとサーバーが 422 を返す） */
export const MAX_MESSAGE_LENGTH = 2000;
/** タブの中に残す件数 */
const MAX_KEPT = 20;

// ログインせずに開ける画面（middleware.ts の PUBLIC_PATHS と同じ並び）。ここでは出さない
const PUBLIC_PATHS = ['/login', '/invite', '/terms', '/privacy'];

export function isPublicPath(pathname: string): boolean {
    return pathname === '/' || PUBLIC_PATHS.some(path => pathname.startsWith(path));
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** 画面の名前は、その画面が自分で出している見出しに合わせる（案内役の言葉と画面の言葉をそろえる） */
function screenName(pathname: string): string | undefined {
    if (pathname === '/projects') return '案件の一覧';
    if (/^\/projects\/[^/]+\/review/.test(pathname)) return '読取確認';
    if (isWorkScreen(pathname)) return '案件の作業画面';
    if (pathname.startsWith('/settings/organization')) return '組織設定';
    if (pathname.startsWith('/settings/users')) return 'ユーザー管理';
    if (pathname.startsWith('/admin')) return '管理者ダッシュボード';
    return undefined;
}

export function isWorkScreen(pathname: string): boolean {
    return /^\/projects\/[^/]+\/?$/.test(pathname);
}

export function buildContext(pathname: string): SupportChatContext {
    const projectId = pathname.match(/^\/projects\/([^/]+)/)?.[1];
    const screen = screenName(pathname);
    return {
        path: pathname,
        project_id: projectId && UUID.test(projectId) ? projectId : null,
        ...(screen ? { screen } : {}),
    };
}

/** サーバーへ送る会話: 誤りの知らせと空の吹き出しを除き、長さの上限に収める */
export function toRequestMessages(messages: SupportChatMessage[]): { role: 'user' | 'assistant'; content: string }[] {
    return messages
        .filter(message => !message.error && message.content)
        .map(({ role, content }) => ({ role, content: content.slice(0, MAX_MESSAGE_LENGTH) }));
}

/** 届いた文字を、最後の（案内役の）吹き出しへ足す */
export function appendToLast(messages: SupportChatMessage[], text: string): SupportChatMessage[] {
    const last = messages[messages.length - 1];
    if (!last || last.role !== 'assistant' || last.error) return messages;
    return [...messages.slice(0, -1), { ...last, content: last.content + text }];
}

/** 送信の終わり方を吹き出しの並びへ反映する。途中まで届いた答えは残し、空のままの吹き出しは消す */
export function settle(messages: SupportChatMessage[], end: SupportChatEnd): SupportChatMessage[] {
    const last = messages[messages.length - 1];
    const received = last?.role === 'assistant' && !last.error && last.content !== '';
    if (end.type === 'done' && received) return messages;
    const kept = last?.role === 'assistant' && !last.error && !received ? messages.slice(0, -1) : messages;
    if (end.type === 'aborted') return kept;
    const content = end.type === 'error' ? end.message
        : end.type === 'unavailable' ? UNAVAILABLE_MESSAGE
        : DISCONNECTED_MESSAGE;
    return [...kept, { role: 'assistant', content, error: true }];
}

// 利用者ごとに分ける（同じタブで別の人がログインし直した時に、前の人の会話を見せない）
const storageKey = (userId: string) => `support-chat:messages:${userId}`;

export function loadMessages(userId: string): SupportChatMessage[] {
    try {
        const saved: unknown = JSON.parse(sessionStorage.getItem(storageKey(userId)) ?? '[]');
        if (!Array.isArray(saved)) return [];
        return saved
            .filter(item => (item?.role === 'user' || item?.role === 'assistant')
                && typeof item.content === 'string' && item.content !== '')
            .map(item => ({ role: item.role, content: item.content, ...(item.error ? { error: true } : {}) }));
    } catch {
        return [];
    }
}

export function saveMessages(userId: string, messages: SupportChatMessage[]): void {
    try {
        sessionStorage.setItem(storageKey(userId), JSON.stringify(messages.slice(-MAX_KEPT)));
    } catch {
        // 保存できない環境（容量・設定）でも会話は続ける
    }
}
