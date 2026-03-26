/** @type {import('next').NextConfig} */
const nextConfig = {
    reactStrictMode: true,
    // manifold-3d ESMモジュール対応
    experimental: {
        esmExternals: 'loose',
        serverComponentsExternalPackages: ['manifold-3d'],
    },
    webpack: (config, { isServer }) => {
        // manifold-3dをクライアント/サーバー両方で外部化
        config.externals = config.externals || [];
        if (Array.isArray(config.externals)) {
            config.externals.push({
                'manifold-3d': 'commonjs manifold-3d',
            });
        }

        // Server-side: 追加の外部化
        if (isServer) {
            if (Array.isArray(config.externals)) {
                config.externals.push('manifold-3d');
            }
        }

        // Client-side build only: exclude Node.js binaries
        if (!isServer) {
            if (Array.isArray(config.externals)) {
                config.externals.push({
                    canvas: "commonjs canvas", // node-canvas を無視
                    bufferutil: "commonjs bufferutil",
                    "utf-8-validate": "commonjs utf-8-validate",
                });
            }

            // Node.js モジュールのfallback（manifold-3d WASM対応）
            config.resolve.fallback = {
                ...config.resolve.fallback,
                module: false,
                fs: false,
                path: false,
                crypto: false,
            };
        }

        return config;
    },
    async headers() {
        return [
            {
                source: '/(.*)',
                headers: [
                    {
                        key: 'Content-Security-Policy',
                        // Allow eval for development/Fabric.js, allow data: and blob: for images/canvases
                        // IMPORTANT: Added http://localhost:8085 to img-src to allow drawing images from backend
                        // IMPORTANT: Added data: to object-src to allow ally.js plugin loading
                        value: "script-src 'self' 'unsafe-eval' 'unsafe-inline' https: http:; object-src 'self' data:; img-src 'self' data: blob: https: http://localhost:8085 http://127.0.0.1:8085; connect-src 'self' https: http: ws: wss: http://localhost:8085 http://127.0.0.1:8085;",
                    },
                ],
            },
            {
                source: '/icon.svg',
                headers: [
                    {
                        key: 'Content-Type',
                        value: 'image/svg+xml; charset=utf-8',
                    },
                ],
            },
        ];
    },
    async rewrites() {
        return [
            {
                source: '/api/:path*',
                destination: (process.env.API_URL || 'http://api:8000') + '/api/:path*'
            },
            {
                source: '/uploads/:path*',
                destination: (process.env.API_URL || 'http://api:8000') + '/uploads/:path*'
            }
        ];
    },
    eslint: {
        // Warning: This allows production builds to successfully complete even if
        // your project has ESLint errors.
        ignoreDuringBuilds: true,
    },
};

export default nextConfig;

