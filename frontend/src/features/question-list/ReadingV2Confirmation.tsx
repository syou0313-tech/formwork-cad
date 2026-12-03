'use client';

import { useCallback, useEffect, useState } from 'react';
import { formatApiError } from '@/constants/errorMessages';
import { API_URL, readingV2Api, spatialCalcApi, type ReadingV2Answer, type ReadingV2Status } from '@/services/api';

const buttonStyle = 'rounded border border-gray-600 px-2 py-1 hover:bg-gray-800 disabled:opacity-40';
const actionNames = { confirm: '承認', unknown: '不明として保留', correct: '訂正' };
const running = (status?: string) => status === 'PENDING' || status === 'RUNNING';

export function ReadingV2Confirmation({ projectId }: { projectId: string }) {
    const [state, setState] = useState<ReadingV2Status | null>(null);
    const [error, setError] = useState('');
    const load = useCallback(async () => {
        setState(await readingV2Api.state(projectId));
        setError('');
    }, [projectId]);
    const reload = useCallback(() => {
        void load().catch(e => setError(formatApiError(e, '確認事項を読み込めませんでした')));
    }, [load]);

    useEffect(reload, [reload]);
    const active = running(state?.reading?.status) || running(state?.calculation?.status);
    useEffect(() => {
        if (!active || error) return;
        const timer = window.setTimeout(reload, 2000);
        return () => window.clearTimeout(timer);
    }, [active, error, reload, state]);

    return (
        <section aria-label="新しい読み取り" className="mb-4 rounded border border-sky-800 bg-gray-900 p-3">
            <h3 className="mb-2 font-bold text-sky-200">新しい読み取り（開発用）</h3>
            {error && (
                <p role="alert" className="mb-2 text-red-300">
                    {error} <button type="button" className={buttonStyle} onClick={reload}>更新する</button>
                </p>
            )}
            {!state && !error && <p role="status">確認事項を読み込んでいます</p>}
            {state && !state.pilot && (
                <p role="status">{state.reading?.stalled ? '読み取りから応答がありません。取込の進み具合を確認してください。' : state.reading?.message ?? '図面取込で「新しい読み取りを試す」を選んでください。'}</p>
            )}
            {state?.pilot && (
                <ColumnConfirmation key={state.pilot.revision} projectId={projectId} state={state}
                    pilot={state.pilot} load={load} />
            )}
        </section>
    );
}

function ColumnConfirmation({ projectId, state, pilot, load }: {
    projectId: string;
    state: ReadingV2Status;
    pilot: NonNullable<ReadingV2Status['pilot']>;
    load: () => Promise<void>;
}) {
    const { source } = pilot;
    const [width, setWidth] = useState(String(source.値.断面_mm[0] ?? ''));
    const [depth, setDepth] = useState(String(source.値.断面_mm[1] ?? ''));
    const [height, setHeight] = useState(String(source.値.高さ_mm ?? ''));
    const [reason, setReason] = useState('');
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const calculating = running(state.calculation?.status);
    const quantity = state.quantity?.値;
    const canCorrect = [width, depth, height].every(value => Number.isFinite(Number(value)) && Number(value) > 0);
    const perform = async (operation: () => Promise<void>) => {
        setBusy(true);
        setError('');
        try {
            await operation();
        } catch (e) {
            setError(formatApiError(e, '操作を完了できませんでした'));
        } finally {
            setBusy(false);
        }
    };
    const answer = (action: ReadingV2Answer['action']) => void perform(async () => {
        await readingV2Api.answer(projectId, {
            action, revision: pilot.revision, reason: reason.trim() || undefined,
            ...(action === 'correct' ? { width_mm: Number(width), depth_mm: Number(depth), height_mm: Number(height) } : {}),
        });
        await load();
    });
    const calculate = () => void perform(async () => {
        await readingV2Api.calculate(projectId, pilot.revision);
        await load();
    });
    const report = (edition: 'draft' | 'submission', format: 'xlsx' | 'pdf') => void perform(async () => {
        const data = await readingV2Api.download(projectId, pilot.revision, edition, format);
        const url = URL.createObjectURL(data);
        const anchor = document.createElement('a');
        anchor.href = url;
        anchor.download = `reading-v2-${edition}.${format}`;
        anchor.click();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
    const drawingUrl = `${API_URL}/api/projects/${projectId}/drawings/${pilot.drawing_id}/pages/${pilot.page}/image?source_sha256=${pilot.sha256}`;
    const fields = [
        { label: '幅（mm）', value: width, set: setWidth },
        { label: '奥行（mm）', value: depth, set: setDepth },
        { label: '高さ（mm）', value: height, set: setHeight },
    ];

    return (
        <div className="space-y-3">
            <div>
                <span className="mr-2 font-semibold">{source.対象}</span>
                <span className={source.状態 === '確定' ? 'text-emerald-300' : 'text-amber-300'}>{source.状態}</span>
                <p className="text-gray-300">{source.理由}</p>
            </div>
            <div>
                <p>根拠　<a href={drawingUrl} target="_blank" rel="noreferrer" className="text-sky-200 underline">
                    {pilot.filename}（{pilot.page}頁）
                </a></p>
                <p className="text-gray-300">{pilot.evidence.値}</p>
            </div>
            <fieldset className="flex flex-wrap items-end gap-2" disabled={busy || calculating}>
                <legend className="mb-1">図面で柱の寸法と、他の部材が側面に接していないことを確かめてください。</legend>
                {fields.map(field => (
                    <label key={field.label} className="flex flex-col gap-1">
                        {field.label}
                        <input type="number" min="0.001" max="100000" step="any" value={field.value}
                            onChange={e => field.set(e.target.value)}
                            className="w-24 rounded border border-gray-600 bg-gray-950 p-1" />
                    </label>
                ))}
                <label className="flex min-w-40 flex-1 flex-col gap-1">
                    理由
                    <input maxLength={200} value={reason} onChange={e => setReason(e.target.value)}
                        className="rounded border border-gray-600 bg-gray-950 p-1" />
                </label>
                <div className="flex flex-wrap gap-2">
                    <button type="button" className={buttonStyle} disabled={!reason.trim() || !canCorrect}
                        onClick={() => answer('correct')}>訂正を保存</button>
                    <button type="button" className={buttonStyle} disabled={!reason.trim()}
                        onClick={() => answer('unknown')}>不明として保留</button>
                    <button type="button" className={buttonStyle}
                        disabled={source.状態 !== '仮' || Number(width) !== source.値.断面_mm[0]
                            || Number(depth) !== source.値.断面_mm[1] || Number(height) !== source.値.高さ_mm}
                        onClick={() => answer('confirm')}>図面と照合して承認</button>
                </div>
            </fieldset>
            {pilot.history.length > 0 && <details>
                <summary>確認の履歴（{pilot.history.length}件）</summary>
                <ul className="pl-4">
                    {pilot.history.map((entry, index) => <li key={index}>
                        {actionNames[entry.action]}．{entry.reason}（変更前 {entry.source.値.断面_mm.map(value => value ?? '不明').join(' × ')} × {entry.source.値.高さ_mm ?? '不明'} mm）
                    </li>)}
                </ul>
            </details>}
            <div className="space-y-1 border-t border-gray-700 pt-2">
                <p role="status">
                    {state.calculation?.stalled ? '計算から応答がありません。中止してから計算し直せます。'
                        : calculating ? '柱の数量を計算しています'
                        : state.calculation?.status === 'FAILED' ? state.calculation.message
                        : quantity ? (quantity['㎡'] == null ? '型枠面積は未計算' : <><span>{quantity['㎡']} ㎡</span>・{quantity['m³']} m³</>)
                        : '計算すると、今の確認内容で帳票を出せます。'}
                </p>
                {quantity && quantity['㎡'] == null && <p>保留理由　{state.quantity?.理由}</p>}
                {!!quantity?.計算の根拠.length && <ul className="text-gray-300">
                    {quantity.計算の根拠.map((line, index) => <li key={index}>{line}</li>)}
                </ul>}
                {!state.can_submit && <p className="text-amber-200">提出用は、柱を承認して計算すると出せます。</p>}
                <div className="flex flex-wrap gap-2">
                    <button type="button" className={buttonStyle} disabled={busy || calculating} onClick={calculate}>計算する</button>
                    {state.calculation?.stalled && (
                        <button type="button" className={buttonStyle} disabled={busy} onClick={() => void perform(async () => {
                            await spatialCalcApi.cancelTask(state.calculation!.task_id);
                            await load();
                        })}>計算を中止する</button>
                    )}
                    <button type="button" className={buttonStyle} disabled={!quantity || busy || calculating} onClick={() => report('draft', 'xlsx')}>仮帳票 Excel</button>
                    <button type="button" className={buttonStyle} disabled={!quantity || busy || calculating} onClick={() => report('draft', 'pdf')}>仮帳票 PDF</button>
                    <button type="button" className={buttonStyle} disabled={!state.can_submit || busy || calculating} onClick={() => report('submission', 'xlsx')}>提出用 Excel</button>
                    <button type="button" className={buttonStyle} disabled={!state.can_submit || busy || calculating} onClick={() => report('submission', 'pdf')}>提出用 PDF</button>
                </div>
            </div>
            {error && <p role="alert">{error} <button type="button" className={buttonStyle} onClick={() => void perform(load)}>更新する</button></p>}
        </div>
    );
}
