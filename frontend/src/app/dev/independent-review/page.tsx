import { notFound } from 'next/navigation';
import { IndependentReviewDemo } from '@/features/independent-review/IndependentReviewDemo';
import { independentReviewPreviewEnabled } from '@/features/independent-review/independentReviewGate';

export const dynamic = 'force-dynamic';

export default function IndependentReviewDevelopmentPage() {
    if (!independentReviewPreviewEnabled(process.env.NODE_ENV, process.env.FORMWORK_INDEPENDENT_REVIEW_PREVIEW)) notFound();
    return <IndependentReviewDemo />;
}
