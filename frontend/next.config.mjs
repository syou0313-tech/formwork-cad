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
        return [
            {
                source: '/api/:path*',
                destination: 'http://localhost:8000/api/:path*',
            },
            {
                source: '/uploads/:path*',
                destination: 'http://localhost:8000/uploads/:path*',
            },
        ];
    },
};

export default nextConfig;

