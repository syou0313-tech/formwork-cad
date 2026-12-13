'use client';

import { useEffect, useId, useRef, useState } from 'react';
import { toast } from 'sonner';
import Link from 'next/link';
import { formatApiError } from '@/constants/errorMessages';
import { ReadinessItemDetails } from '@/features/readiness/ReadinessItemDetails';
import { useProjectEditRestriction } from '@/hooks/useProjectEditRestriction';
import { useGuardedClose } from '@/hooks/useGuardedClose';
import { floorsApi, readinessApi, type ReadinessItem } from '@/services/api';
import { useProjectStore } from '@/store/useProjectStore';

type TaskProps = { projectId: string; onBack: () => void };

function QuestionTask({ title, children, onBack, dirty = false, busy = false }: {
    title: string; children: React.ReactNode; onBack: () => void; dirty?: boolean; busy?: boolean;
}) {
    const close = useGuardedClose(onBack, { dirty, busy });
    const id = useId();
    const panel = useRef<HTMLDivElement>(null);
    useEffect(() => { panel.current?.focus(); }, []);
    return <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
        <div role="dialog" aria-modal="true" aria-labelledby={id} ref={panel} tabIndex={-1}
            className="max-h-[90vh] w-full max-w-xl space-y-4 overflow-y-auto rounded-lg border border-gray-700 bg-gray-900 p-5 text-gray-100 shadow-xl outline-none">
            <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-lg font-bold" id={id}>{title}</h2>
                <button type="button" onClick={close} disabled={busy}
                    className="rounded border border-gray-500 px-3 py-2 text-sm hover:bg-gray-800 disabled:opacity-50">
                    質問の一覧に戻る
                </button>
            </div>
            {children}
        </div>
    </div>;
}

/** サーバーの質問は複数階をまとめた1行。名前の解析や階の切替をせず、選択した未設定の階のIDだけを送る。 */
export function FloorHeightQuestion({ projectId, onBack }: TaskProps) {
    const project = useProjectStore(s => s.currentProject);
    const floors = project?.floors.filter(f => f.story_height == null) ?? [];
    const [floorId, setFloorId] = useState(floors[0]?.id ?? '');
    const [height, setHeight] = useState('');
    const [error, setError] = useState('');
    const [busy, setBusy] = useState(false);
    const saving = useRef(false);
    const floor = floors.find(f => f.id === floorId);
    const approved = project?.settings?.status === 'approved';
    const { restriction, denyEdit } = useProjectEditRestriction();
    const disabled = busy || !!restriction;
    const saved = project?.floors.find(f => f.id === floorId);
    const save = async () => {
        if (saving.current || !floor || approved || disabled) return;
        const value = height.trim().normalize('NFKC');
        const meters = Number(value);
        if (!/^(?:\d+\.?\d*|\.\d+)$/.test(value) || !(meters > 0 && meters <= 50)) {
            setError('階高は0より大きく50以下の数で入力してください。単位はmです。');
            return;
        }
        const state = useProjectStore.getState();
        if (state.currentProject?.id !== projectId) return;
        saving.current = true;
        setBusy(true);
        setError('');
        try {
            await floorsApi.update(floor.id, { story_height: meters, only_if_story_height_unset: true });
            if (!state.invalidateCalculation(projectId)) return;
            state.bumpReadiness();
            const refreshed = await state.fetchProject(projectId, { onlyIfCurrent: true });
            if (useProjectStore.getState().currentProject?.id !== projectId) return;
            if (refreshed) toast.success(`${floor.name}の階高を ${meters} m で保存しました。再計算が必要です。`);
            else toast.warning('階高は保存されました。表示を更新できなかったため案件を読み直してください。');
            onBack();
        } catch (cause) {
            const status = (cause as { response?: { status?: number } })?.response?.status;
            if (status === 403) {
                denyEdit();
            } else if (status === 409) {
                setError(formatApiError(cause, '階高または案件が更新されました。'));
                if (!state.invalidateCalculation(projectId)) return;
                state.bumpReadiness();
                await state.fetchProject(projectId, { onlyIfCurrent: true });
            } else {
                setError(formatApiError(cause, '階高の保存を確認できませんでした。'));
            }
        } finally {
            saving.current = false;
            setBusy(false);
        }
    };
    return <QuestionTask title="未設定の階高を入力" onBack={onBack} busy={busy} dirty={height !== ''}>
        {approved ? <p role="alert">承認済みのため変更できません。</p> :
            !floor ? <p role="alert">{saved?.story_height != null
                ? `${saved.name}の階高は ${saved.story_height} m に設定済みです。入力した ${height} m で上書きしていません。`
                : '未設定の階を特定できません。案件を読み直してください。'}</p> :
            <form className="space-y-4" onSubmit={event => { event.preventDefault(); void save(); }}>
                {restriction && <p role="note" className="text-amber-200">{restriction}</p>}
                <p className="text-sm text-gray-300">支保工の単価区分に使う高さです。図面で確認できない場合は未設定のまま戻れます。</p>
                <div className="grid grid-cols-2 gap-3">
                    <label>対象の階
                        <select className="mt-1 w-full rounded border border-gray-600 bg-gray-800 p-2"
                            disabled={disabled} value={floor.id} onChange={event => {
                                if (height && !window.confirm('未保存の階高を破棄して別の階を選びますか？')) return;
                                setFloorId(event.target.value); setHeight(''); setError('');
                            }}>
                            {floors.map(f => <option key={f.id} value={f.id}>{f.name}</option>)}
                        </select>
                    </label>
                    <label>階高（m）
                        <input type="text" inputMode="decimal" autoComplete="off" value={height} disabled={disabled}
                            onChange={event => { setHeight(event.target.value); setError(''); }}
                            className="mt-1 w-full rounded border border-gray-600 bg-gray-800 p-2 text-right" />
                    </label>
                </div>
                {error && <p role="alert" className="text-amber-200">{error}</p>}
                <button disabled={disabled || !height.trim()} className="w-full rounded bg-sky-700 p-3 font-bold hover:bg-sky-600 disabled:opacity-50">
                    {busy ? '保存中…' : `${floor.name}の階高を保存して一覧に戻る`}
                </button>
            </form>}
    </QuestionTask>;
}

/** 選択した準備項目だけを開く。応答が古い間は前の候補を操作させない。 */
export function ReadinessQuestion({ projectId, itemKey, onBack, onWorkspace, onCalculate, onImport }: TaskProps & {
    itemKey: string; onWorkspace: () => void; onCalculate?: () => void; onImport: () => void;
}) {
    const { restriction } = useProjectEditRestriction();
    const approved = useProjectStore(s => s.currentProject?.settings?.status === 'approved');
    const revision = useProjectStore(s => s.readinessRevision);
    const [attempt, setAttempt] = useState(0);
    const [item, setItem] = useState<ReadinessItem | null>(null);
    const [error, setError] = useState('');
    useEffect(() => {
        let active = true;
        setError('');
        setItem(null);
        readinessApi.get(projectId).then(data => {
            if (!active) return;
            const current = data.items.find(i => i.key === itemKey);
            if (current) setItem(current);
            else setError('現在の積算準備にこの項目はありません。質問の一覧を読み直してください。');
        }).catch(cause => {
            if (active) setError(formatApiError(cause, '積算準備を確認できませんでした。'));
        });
        return () => { active = false; };
    }, [projectId, itemKey, revision, attempt]);
    const openMember = () => {
        const state = useProjectStore.getState();
        if (!item?.member_id || !item.floor_id || state.currentProject?.id !== projectId) return;
        if (!state.currentProject.floors.some(f => f.id === item.floor_id)) {
            setError('対象の階が見つかりません。案件を読み直してください。');
            return;
        }
        if (state.hasPendingSaves || state.lastSaveError || state.memberConflicts.length) {
            toast.warning('保存状況を確認してから部材を切り替えてください。');
            return;
        }
        state.setCurrentFloor(item.floor_id);
        state.setSelection([item.member_id]);
        onWorkspace();
        toast.info('右の欄で部材を直してから、上部の「質問の一覧」で続けてください。');
    };
    const button = 'inline-block rounded bg-sky-700 px-3 py-2 font-medium text-white hover:bg-sky-600';
    const review = item?.target === 'review' || itemKey === 'needs_review';
    return <QuestionTask title="積算準備チェック" onBack={onBack}>
        {error ? <p role="alert" className="text-amber-200">{error}{' '}
            <button type="button" className="underline" onClick={() => setAttempt(n => n + 1)}>再取得</button>
        </p> : item ? <section data-readiness-key={item.key} className="space-y-2 text-sm">
            <h3 className="text-base font-medium">{item.label_ja}</h3>
            {item.level !== 'ok' && item.hint_ja && <p>{item.hint_ja}</p>}
            {restriction && <p role="note" className="text-amber-200">{restriction}</p>}
            <fieldset disabled={!!restriction && item.key !== 'watch_suspicions'}>
                <ReadinessItemDetails item={item} />
            </fieldset>
            {item.level !== 'ok' && review &&
                <Link className={button} href={`/projects/${projectId}/review${item.floor_id ? `?floor=${encodeURIComponent(item.floor_id)}` : ''}`}
                    prefetch={false} onNavigate={onWorkspace}>読取確認で開く</Link>}
            {item.target === 'member' && item.member_id && item.floor_id &&
                <button type="button" className={button} onClick={openMember}>対象の部材を開く</button>}
            {!approved && !restriction && item.target === 'calculate' && onCalculate &&
                <button type="button" className={button} onClick={onCalculate}>積算を実行する</button>}
            {!approved && !restriction && itemKey === 'last_import' &&
                <button type="button" className={button} onClick={onImport}>図面の取込を開く</button>}
        </section> : <p role="status">準備状況を確認しています…</p>}
    </QuestionTask>;
}
