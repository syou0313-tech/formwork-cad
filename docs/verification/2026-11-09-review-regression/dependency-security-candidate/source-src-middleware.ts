/**
 * Next.js Middleware
 * Cookie認証ガード
 */
import { NextResponse } from 'next/server';
import type { NextRequest } from 'next/server';

// 認証不要なパス
const PUBLIC_PATHS = [
    '/login',
    '/invite',
    '/_next',
    '/favicon.ico',
    '/favicon.svg',
    '/terms',
    '/privacy',
    '/api',  // APIはバックエンドで認証
];

// パスが公開パスかどうかをチェック
function isPublicPath(pathname: string): boolean {
    return PUBLIC_PATHS.some(path => pathname.startsWith(path));
}

export function middleware(request: NextRequest) {
    const { pathname } = request.nextUrl;

    // 公開パスはスキップ
    if (isPublicPath(pathname)) {
        return NextResponse.next();
    }

    // ルートパス（/）は認証不要
    if (pathname === '/') {
        return NextResponse.next();
    }

    // Cookieからトークン取得
    const accessToken = request.cookies.get('access_token')?.value;

    // トークンがない場合はログインページへ
    if (!accessToken) {
        const loginUrl = new URL('/login', request.url);
        loginUrl.searchParams.set('redirect', pathname);
        return NextResponse.redirect(loginUrl);
    }

    // トークンがある場合は続行
    // Note: トークンの有効性検証はバックエンド側で行う
    return NextResponse.next();
}

export const config = {
    matcher: [
        /*
         * Match all request paths except for the ones starting with:
         * - api/ (backend への rewrite。ここを通すと Next.js が要求の本文を 10MB で打ち切る。
         *   認証は backend が見るので middleware で見るものがない)
         * - _next/static (static files)
         * - _next/image (image optimization files)
         * - favicon.ico (favicon file)
         */
        '/((?!api/|_next/static|_next/image|favicon.ico).*)',
    ],
};
