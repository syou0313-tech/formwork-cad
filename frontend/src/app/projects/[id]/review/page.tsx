'use client';

import { use, useEffect, useState } from 'react';
import { ReadingReview } from '@/features/reading-review/ReadingReview';

export default function ReadingReviewPage({ params }: { params: Promise<{ id: string }> }) {
    const { id } = use(params);
    const [hydrated, setHydrated] = useState(false);
    useEffect(() => { setHydrated(true); }, []);
    if (!hydrated) return null;
    // 「次にすること」から来た時は、直す部材のある階から開く
    return <ReadingReview projectId={id} initialFloorId={new URLSearchParams(window.location.search).get('floor')} />;
}
