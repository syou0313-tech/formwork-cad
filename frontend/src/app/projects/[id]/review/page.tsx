'use client';

import { use, useEffect, useState } from 'react';
import { ReadingReview } from '@/features/reading-review/ReadingReview';
import { reviewTarget } from '@/features/reading-review/reviewTarget';

export default function ReadingReviewPage({ params }: { params: Promise<{ id: string }> }) {
    const { id } = use(params);
    const [hydrated, setHydrated] = useState(false);
    useEffect(() => { setHydrated(true); }, []);
    if (!hydrated) return null;
    // 「次にすること」から来た時は、直す部材のある階から開く
    const search = new URLSearchParams(window.location.search);
    return <ReadingReview projectId={id} initialFloorId={search.get('floor')} initialTarget={reviewTarget(search)} />;
}
