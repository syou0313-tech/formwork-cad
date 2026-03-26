import { NextRequest, NextResponse } from 'next/server';

const BACKEND_URL = process.env.BACKEND_URL || 'http://localhost:8000';

export async function GET(request: NextRequest) {
    try {
        const response = await fetch(`${BACKEND_URL}/api/auth/me`, {
            headers: {
                cookie: request.headers.get('cookie') || '',
            },
        });

        if (!response.ok) {
            return NextResponse.json(null, { status: 401 });
        }

        const data = await response.json();
        return NextResponse.json(data);
    } catch (error) {
        console.error('Auth check proxy error:', error);
        return NextResponse.json(null, { status: 401 });
    }
}
