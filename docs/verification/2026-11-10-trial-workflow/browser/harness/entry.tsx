import React from 'react';
import { createRoot } from 'react-dom/client';
import { ReadingReview } from '@/features/reading-review/ReadingReview';
import { state, change, calls, mutations, previews, controlPreview, trialCalls, controlTrial } from './mocks';
const root = createRoot(document.getElementById('root')!);
const render = () => root.render(<ReadingReview projectId={state.currentProject.id} />);
(window as any).__fixture = { change(field: string, value: string) { change(field, value); render(); }, calls, mutations, previews, controlPreview, trialCalls, controlTrial };
render();
