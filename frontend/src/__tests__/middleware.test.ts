// @vitest-environment node
import { describe, expect, it } from 'vitest';
import { NextRequest } from 'next/server';
import { middleware } from '@/middleware';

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
