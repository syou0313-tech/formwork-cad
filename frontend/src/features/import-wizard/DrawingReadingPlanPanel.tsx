import { useEffect, useId, useState } from 'react';
import { formatApiError } from '@/constants/errorMessages';
import { drawingsApi, type DrawingReadingPlan } from '@/services/api';

export function DrawingReadingPlanPanel({ projectId, drawingId }: { projectId: string; drawingId: string }) {
    const id = useId();
    const [open, setOpen] = useState(false);
    const [attempt, setAttempt] = useState(0);
    const [state, setState] = useState<{ plan?: DrawingReadingPlan; error?: string }>({});

    useEffect(() => {
        if (!open) return;
        const controller = new AbortController();
        setState({});
        drawingsApi.readingPlan(projectId, drawingId, controller.signal).then(plan => {
            if (!controller.signal.aborted) setState({ plan });
        }).catch(error => {
            if (!controller.signal.aborted) setState({ error: formatApiError(error, '資料の種類と頁を確認できませんでした。') });
        });
        return () => controller.abort();
    }, [open, attempt, projectId, drawingId]);

    return (
        <div className="w-full max-w-2xl text-sm">
            <button type="button" aria-expanded={open} aria-controls={id}
                onClick={() => setOpen(value => !value)}
                className="rounded border border-gray-500 px-3 py-1.5 text-gray-200 hover:bg-gray-800">
                資料の種類・頁を確認
            </button>
            <div id={id} hidden={!open} className="mt-2 rounded border border-gray-600 p-3 text-left">
                <p className="text-xs text-gray-300">PDFの文字とファイル名から推定します。</p>
                {open && !state.plan && !state.error && <p role="status">確認中…</p>}
                {state.error && <>
                    <p role="alert" className="mt-2 text-amber-200">{state.error}</p>
                    <button type="button" className="mt-2 rounded border px-2 py-1"
                        onClick={() => setAttempt(n => n + 1)}>もう一度確認する</button>
                </>}
                {state.plan && <>
                    <p role="status" className="my-2 font-medium">
                        資料の候補　{state.plan.recommended_kind_label}（全{state.plan.pages.length}頁）
                    </p>
                    <div tabIndex={0} role="region" aria-label="各頁の用途と確認先" className="max-h-52 overflow-auto">
                        <table className="w-full text-left text-xs text-gray-200">
                            <thead><tr>{['頁', '表題', '用途', '確認先'].map(label =>
                                <th key={label} scope="col" className="px-2 py-1">{label}</th>)}</tr></thead>
                            <tbody>{state.plan.pages.map(page => (
                                <tr key={page.page} className="border-t border-gray-700">
                                    <th scope="row" className="px-2 py-1">{page.page}</th>
                                    <td className="px-2 py-1">{page.title || '表題不明'}</td>
                                    <td className="px-2 py-1">{page.role_label}</td>
                                    <td className="px-2 py-1">{page.destination_label}
                                        {page.reason && <span className="block text-gray-300">{page.reason}</span>}
                                    </td>
                                </tr>
                            ))}</tbody>
                        </table>
                    </div>
                </>}
            </div>
        </div>
    );
}
