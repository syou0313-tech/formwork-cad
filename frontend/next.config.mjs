/** @type {import('next').NextConfig} */
const nextConfig = {
    output: 'standalone',
    eslint: {
        // 警告があってもビルドを続行（Fabric.js v6の型定義問題対応）
        ignoreDuringBuilds: true,
    },
    typescript: {
        // 型エラーがあってもビルドを続行
        ignoreBuildErrors: true,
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

