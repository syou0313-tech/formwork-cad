// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { NextRequest } from 'next/server';
import { config, middleware } from '@/middleware';

const anonymous = (path: string) => middleware(new NextRequest(`http://localhost:3000${path}`));

describe('未ログインで読めるパス', () => {
    it.each(['/terms', '/privacy', '/favicon.svg', '/login'])('%s は転送しない', path => {
        const res = anonymous(path);
        expect(res.headers.get('x-middleware-next')).toBe('1');
    });

    it('/projects はログイン画面へ戻り先つきで転送する', () => {
        const res = anonymous('/projects');
        expect(res.status).toBe(307);
        expect(res.headers.get('location')).toBe('http://localhost:3000/login?redirect=%2Fprojects');
    });
});

describe('middleware の対象', () => {
    const matcher = new RegExp(`^${config.matcher[0]}$`);

    it.each(['/api/projects/1/drawings', '/api/auth/login', '/_next/static/a.js'])(
        '%s は通さない（通すと Next.js が要求の本文を 10MB で打ち切る）',
        path => {
            expect(matcher.test(path)).toBe(false);
        },
    );

    it.each(['/projects', '/login', '/admin', '/apidocs'])('%s は通す', path => {
        expect(matcher.test(path)).toBe(true);
    });
});
