'use client';

import { useEffect } from 'react';
import { useRouter } from 'next/navigation';

export default function SignupPage() {
    const router = useRouter();

    useEffect(() => {
        // 開発環境では認証を無効化し、ホームページにリダイレクト
        router.push('/');
    }, [router]);

    return (
        <div className="min-h-screen flex items-center justify-center bg-gray-50">
            <div className="text-center">
                <p className="text-gray-600">リダイレクト中...</p>
            </div>
        </div>
    );
}
