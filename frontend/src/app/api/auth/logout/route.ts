import { NextRequest, NextResponse } from 'next/server';

const BACKEND_URL = process.env.BACKEND_URL || 'http://localhost:8000';

export async function POST(request: NextRequest) {
    try {
        const response = await fetch(`${BACKEND_URL}/api/auth/logout`, {
            method: 'POST',
            headers: {
                cookie: request.headers.get('cookie') || '',
            },
        });

        const res = NextResponse.json({ success: true });

        // backend は access_token / refresh_token の削除を Set-Cookie で返すが、
        // 旧実装はそれを捨てて存在しない 'session' だけを空にしていた。
        // そのためログアウトしてもブラウザにトークンが残り、
        // 直後の /api/auth/me が 200 を返した（＝最大1時間ログイン状態のまま。2026-08-16 実測）。
        // backend の削除指示をそのまま通す。
        const headers = response.headers as Headers & { getSetCookie?: () => string[] };
        const cookies =
            typeof headers.getSetCookie === 'function'
                ? headers.getSetCookie()
                : (response.headers.get('set-cookie') ? [response.headers.get('set-cookie') as string] : []);

        for (const cookie of cookies) {
            res.headers.append('set-cookie', cookie);
        }

        // backend へ到達できなかった場合の保険（トークンを確実にブラウザから消す）
        if (cookies.length === 0) {
            res.cookies.set('access_token', '', { maxAge: 0, path: '/' });
            res.cookies.set('refresh_token', '', { maxAge: 0, path: '/' });
        }

        return res;
    } catch (error) {
        console.error('Logout proxy error:', error);
        // 通信自体が失敗しても、ブラウザ側のトークンは消して「ログアウトした」状態にする
        const res = NextResponse.json({ success: true });
        res.cookies.set('access_token', '', { maxAge: 0, path: '/' });
        res.cookies.set('refresh_token', '', { maxAge: 0, path: '/' });
        return res;
    }
}
