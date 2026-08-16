import { NextRequest, NextResponse } from 'next/server';

const BACKEND_URL = process.env.BACKEND_URL || 'http://localhost:8000';

/**
 * ブラウザ→ngrok→Next→backend の経路で「実際のスキーム」を backend へ伝える。
 *
 * backend の _cookie_secure() は X-Forwarded-Proto を見て Cookie の Secure を決める。
 * next.config.mjs の rewrites 経由（/api/auth/refresh 等）は Next が自動で
 * X-Forwarded-* を付けるので Secure が付くが、この手書きプロキシは素の fetch のため
 * 何も渡らず、backend からは「http のリクエスト」に見えていた。
 * 結果、ngrok(https) 経由のログインでだけ access_token / refresh_token に
 * Secure が付かず、平文 http へ誘導されると送信され得る状態だった（2026-08-16 実測で確認）。
 */
function forwardedHeaders(request: NextRequest): Record<string, string> {
    const url = new URL(request.url);
    const proto = request.headers.get('x-forwarded-proto') || url.protocol.replace(':', '');
    const host = request.headers.get('x-forwarded-host') || request.headers.get('host') || url.host;
    return {
        'x-forwarded-proto': proto,
        'x-forwarded-host': host,
    };
}

/** backend が返した Set-Cookie を 1 本残らずブラウザへ渡す（複数本ある） */
function forwardSetCookie(from: Response, to: NextResponse): void {
    const headers = from.headers as Headers & { getSetCookie?: () => string[] };
    const cookies =
        typeof headers.getSetCookie === 'function'
            ? headers.getSetCookie()
            : (from.headers.get('set-cookie') ? [from.headers.get('set-cookie') as string] : []);

    for (const cookie of cookies) {
        to.headers.append('set-cookie', cookie);
    }
}

export async function POST(request: NextRequest) {
    try {
        const body = await request.json();

        const response = await fetch(`${BACKEND_URL}/api/auth/login`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                ...forwardedHeaders(request),
            },
            body: JSON.stringify(body),
        });

        const data = await response.json();

        if (!response.ok) {
            return NextResponse.json(data, { status: response.status });
        }

        // Set cookie from backend response
        const res = NextResponse.json(data);
        forwardSetCookie(response, res);

        return res;
    } catch (error) {
        console.error('Login proxy error:', error);
        return NextResponse.json(
            { detail: 'Internal server error' },
            { status: 500 }
        );
    }
}
