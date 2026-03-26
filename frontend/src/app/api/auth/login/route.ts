import { NextRequest, NextResponse } from 'next/server';

const BACKEND_URL = process.env.BACKEND_URL || 'http://localhost:8000';

export async function POST(request: NextRequest) {
    try {
        const body = await request.json();

        const response = await fetch(`${BACKEND_URL}/api/auth/login`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
            },
            body: JSON.stringify(body),
        });

        const data = await response.json();

        if (!response.ok) {
            return NextResponse.json(data, { status: response.status });
        }

        // Set cookie from backend response
        const res = NextResponse.json(data);

        // If backend sets cookies, forward them
        const setCookie = response.headers.get('set-cookie');
        if (setCookie) {
            res.headers.set('set-cookie', setCookie);
        }

        return res;
    } catch (error) {
        console.error('Login proxy error:', error);
        return NextResponse.json(
            { detail: 'Internal server error' },
            { status: 500 }
        );
    }
}
