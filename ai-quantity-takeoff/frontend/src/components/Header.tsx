'use client';

import { usePathname } from 'next/navigation';

export default function Header() {
    const pathname = usePathname();

    // Don't show header on auth pages
    if (pathname === '/login' || pathname === '/signup') {
        return null;
    }

    // Header is now hidden - CAD editor has its own toolbar
    return null;
}
