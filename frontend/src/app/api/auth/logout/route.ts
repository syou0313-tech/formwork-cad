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

        // Clear any cookies
        res.cookies.set('session', '', { maxAge: 0 });

        return res;
    } catch (error) {
        console.error('Logout proxy error:', error);
        return NextResponse.json({ success: true });
    }
}
