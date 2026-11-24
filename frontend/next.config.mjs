import { dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

/** @type {import('next').NextConfig} */
const nextConfig = {
    output: 'standalone',
    poweredByHeader: false,
    async headers() {
        return [{
            source: '/:path*',
            headers: [
                // このホストだけを対象にする（共有ドメインの子や preload は対象にしない）。
                { key: 'Strict-Transport-Security', value: 'max-age=31536000' },
                { key: 'X-Content-Type-Options', value: 'nosniff' },
                { key: 'X-Frame-Options', value: 'DENY' },
                { key: 'Referrer-Policy', value: 'strict-origin-when-cross-origin' },
            ],
        }];
    },
    outputFileTracingRoot: dirname(fileURLToPath(import.meta.url)),
    eslint: {
        // 既存のlint負債は別途検査し、型検査はビルドで必須とする。
        ignoreDuringBuilds: true,
    },
    experimental: {
        // rewrite の応答待ち（既定 30 秒）。画面の最長の待ちはアップロードの 600 秒
        // （services/api.ts）なので、それを超える 15 分にする。超えたら切れる
        proxyTimeout: 15 * 60 * 1000,
        // rewrite の本文の上限（既定 10MB）。名前と違い middleware の対象外でも効く
        // （next/dist/server/lib/router-utils/resolve-routes.js）。本文は認証の前に Next.js のメモリへ
        // 溜まる（実測: 未認証の 280MB を 3 本で最大 992MiB）ので、画面の上限 100MB
        //（lib/drawing-file-formats.ts）に multipart の枠の余裕 1MB を足すだけにする。
        // backend の上限 300MB まで受けるには、入口に振り分け役を置いて Next.js を通さない形が要る
        middlewareClientMaxBodySize: 101 * 1024 * 1024,
    },
    async rewrites() {
        // Docker環境: backend コンテナの内部ホスト名を使用
        // NEXT_PUBLIC_API_URL が設定されていればそれを使い、なければ Docker 内部通信
        const backendUrl = process.env.BACKEND_INTERNAL_URL || 'http://backend:8000';
        return [
            {
                source: '/api/:path*',
                destination: `${backendUrl}/api/:path*`,
            },
            // /uploads の転送は 2026-07-28 フェーズ2-2 で撤去。
            // 機密図面が ngrok 経由でも無認証ダウンロード可能だった（backend 側の
            // StaticFiles マウントも同時撤去。図面アクセスは認証付き API のみ）
        ];
    },
};

export default nextConfig;
