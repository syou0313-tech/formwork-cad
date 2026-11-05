/**
 * ログイン後の戻り先を、自サイトのパスだけに絞る。
 *
 * 「/ で始まる」「解析後の origin が同じ」だけでは足りない。
 * '/.//evil.com' は origin が同じまま pathname が '//evil.com' へ正規化され、
 * '/\evil.com' やタブ・改行を含む形は別の origin に解決される。
 */
const CONTROL_OR_BACKSLASH = /[\\\u0000-\u001f\u007f]/;  // eslint-disable-line no-control-regex
const PARSE_BASE = 'https://same-origin.invalid';

export function safeRedirectPath(raw: string | null | undefined, fallback = '/projects'): string {
    if (!raw || !raw.startsWith('/') || CONTROL_OR_BACKSLASH.test(raw)) return fallback;

    let url: URL;
    try {
        url = new URL(raw, PARSE_BASE);
    } catch {
        return fallback;
    }
    if (url.origin !== PARSE_BASE) return fallback;

    const path = `${url.pathname}${url.search}${url.hash}`;
    if (path.startsWith('//')) return fallback;
    // ログイン画面へ戻すと、ログイン後にまた同じ画面へ来てしまう
    if (url.pathname === '/login' || url.pathname.startsWith('/login/')) return fallback;
    return path;
}
