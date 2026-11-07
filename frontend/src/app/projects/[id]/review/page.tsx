'use client';

import { use, useEffect, useState } from 'react';
import { ReadingReview } from '@/features/reading-review/ReadingReview';

export default function ReadingReviewPage({ params }: { params: Promise<{ id: string }> }) {
    const { id } = use(params);
    const [hydrated, setHydrated] = useState(false);
    useEffect(() => { setHydrated(true); }, []);
    if (!hydrated) return null;
    return <ReadingReview projectId={id} />;
}
