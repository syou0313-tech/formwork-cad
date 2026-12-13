import { useEffect, useState } from 'react';
import { formatApiError } from '@/constants/errorMessages';
import { ReadingV2View } from './ReadingV2View';
import { readingV2ViewApi, type ReadingConnection, type Summary } from './readingV2ViewApi';

type SavedReadingState = { connection?: ReadingConnection; summary?: Summary; error?: string };

const buttonStyle = 'rounded border border-sky-600 px-2 py-1 text-sky-200 hover:bg-sky-900/50 disabled:opacity-50';

export function SavedReadingPanel({ projectId, onOpenImport, readOnly }: {
    projectId: string; onOpenImport: () => void; readOnly: boolean;
}) {
    const [state, setState] = useState<SavedReadingState>({});
    const [attempt, setAttempt] = useState(0);

    useEffect(() => {
        let active = true;
        let timer: ReturnType<typeof setTimeout>;
        const load = async () => {
            try {
                const connection = await readingV2ViewApi.getConnection(projectId);
                if (!active) return;
                if (connection.status === 'pending' || connection.status === 'running') {
                    setState({ connection });
                    timer = setTimeout(load, 2000);
                } else if (connection.status === 'completed') {
                    const summary = await readingV2ViewApi.getSummary(projectId);
                    if (!active) return;
                    if (!connection.drawing_id || summary.原図?.図面の番号 !== connection.drawing_id || !summary.原本の指紋) {
                        setState({ error: '接続した図面と読取結果を照合できませんでした。' });
                        return;
                    }
                    setState({ connection, summary });
                } else {
                    setState({ connection });
                }
            } catch (error) {
                if (active) setState({ error: formatApiError(error, '保存した読取結果の状態を確認できませんでした') });
            }
        };
        void load();
        return () => { active = false; clearTimeout(timer); };
    }, [projectId, attempt]);

    if (state.summary) {
        return <section aria-label="保存した読取結果" className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-b-lg bg-[#fbfaf6]"
            data-testid="reading-v2-view">
            <p className="shrink-0 border-b border-emerald-900/20 px-3 py-2 text-emerald-950">
                照合した原図　<strong className="break-all">{state.summary.原図?.ファイル名}</strong>
            </p>
            <ReadingV2View projectId={projectId} initialSummary={state.summary}
                savedDrawingId={state.connection.drawing_id} readOnly={readOnly} />
        </section>;
    }

    const { connection, error } = state;
    const canChooseDrawing = connection?.status === 'idle' || connection?.status === 'failed';
    return <section aria-label="保存した読取結果" className="overflow-auto px-5 py-4">
        {error ? <p role="alert">{error} <button type="button" className={buttonStyle} onClick={() => {
            setState({});
            setAttempt(value => value + 1);
        }}>状態を読み直す</button></p>
        : connection?.status === 'failed' ? <p role="alert">{connection.message || '保存した読取結果を照合できませんでした。'}</p>
        : <p role="status">{connection?.status === 'idle' ? '図面取込で、照合するPDFを選んでください。'
            : connection?.message || '保存した読取結果を確認しています。'}</p>}
        {canChooseDrawing && <button type="button" disabled={readOnly} onClick={onOpenImport} className={`mt-3 ${buttonStyle}`}>
            図面取込を開く
        </button>}
    </section>;
}
