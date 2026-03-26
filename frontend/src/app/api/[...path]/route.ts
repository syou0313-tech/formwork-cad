import { NextRequest, NextResponse } from 'next/server';

const BACKEND_URL = process.env.BACKEND_URL || 'http://localhost:8000';

async function proxy(request: NextRequest, { params }: { params: { path: string[] } }) {
    return NextResponse.json({
        message: "Proxy is working",
        path: params.path,
        backend: BACKEND_URL
    });
}

export const GET = proxy;
export const POST = proxy;
export const PUT = proxy;
export const DELETE = proxy;
export const PATCH = proxy;
