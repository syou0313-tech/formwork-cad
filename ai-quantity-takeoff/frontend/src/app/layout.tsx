import type { Metadata } from 'next'
import { Inter } from 'next/font/google'
import './globals.css'
import Header from '@/components/Header'

const inter = Inter({ subsets: ['latin'] })

export const dynamic = 'force-dynamic';

export const metadata: Metadata = {
    title: 'AI Quantity Takeoff',
    description: 'AI-Powered Estimation Agent',
    other: {
        'google': 'notranslate',
    },
}

export default function RootLayout({
    children,
}: {
    children: React.ReactNode
}) {
    return (
        <html lang="en" translate="no">
            <body className={`${inter.className} notranslate`} suppressHydrationWarning={true} translate="no">
                <div className="flex flex-col min-h-screen">
                    <Header />
                    {children}
                </div>
            </body>
        </html>
    )
}
