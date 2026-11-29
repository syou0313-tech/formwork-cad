/**
 * 拾う工区（施工の範囲）の画面（板 T-K0 の (3)・決定 24・2026-11-29）
 *
 * 施工業者が 2 社入る現場では、最初に「どこがうちの工事か」を決めてから拾う。工区の決めごとがある現場では
 * 「この現場は A 工区・B 工区に分かれています（境は XA7）。拾うのはどちらですか。境の線の上の部材はどう扱いますか」を
 * 聞く（文はサーバーの question_texts）。答えると、画面と帳票の合計が選んだ範囲だけになる（部材は計算し直さない）。
 * 工区の決めごとが無い現場では聞かず、境を入れたい人だけが下の欄から入れる。
 *
 * - 読むのは GET /api/projects/{id}/work-zones（工区ごとの小計つき）、書くのは PUT（操作の記録に残る）
 * - 今の値のまま「この範囲で拾う」を押しても答えになる（質問の一覧で済になる）
 * - 承認（確定）済みの案件はサーバーが 409 で断る。理由をそのまま見せ、編集できなくする
 *
 * 開くのは質問の一覧の最初の問いと、ヘッダーの「その他」。開閉はストアが持つ。
 */
'use client';

import React, { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { toast } from 'sonner';
import { formatApiError } from '@/constants/errorMessages';
import { useEscapeToClose } from '@/hooks/useEscapeToClose';
import { workZonesApi, type WorkZoneReport } from '@/services/api';
import { useProjectStore } from '@/store/useProjectStore';
import {
    STRADDLE_OPTIONS, areaText, bodyFromDraft, draftErrors, draftFromReport, selectOptions, zoneLabel,
    type WorkZoneDraft,
} from './workZoneModel';

export const SAVED_MESSAGE = '拾う工区を保存しました。合計は選んだ範囲だけになります（部材は計算し直しません）';

export const WorkZoneDialog: React.FC = () => {
    const open = useProjectStore(s => s.workZoneOpen);
    const projectId = useProjectStore(s => s.currentProject?.id);
    if (!open || !projectId) return null;
    // 案件が変わったら作り直す（前の案件の入力を持ち越さない）
    return <WorkZoneBody key={projectId} projectId={projectId} />;
};

function statusOf(error: unknown): number | undefined {
    return (error as { response?: { status?: number } } | null | undefined)?.response?.status;
}

function WorkZoneBody({ projectId }: { projectId: string }) {
    const setOpen = useProjectStore(s => s.setWorkZoneOpen);
    const approved = useProjectStore(s => (s.currentProject?.settings as Record<string, unknown> | undefined)?.status)
        === 'approved';
    const bumpReadiness = useProjectStore(s => s.bumpReadiness);
    const fetchCalculation = useProjectStore(s => s.fetchCalculation);
    const [report, setReport] = useState<WorkZoneReport | null>(null);
    const [draft, setDraft] = useState<WorkZoneDraft>(() => draftFromReport(null));
    const [loading, setLoading] = useState(true);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<string | null>(null);
    // 断られた理由（確定済み＝409・権限が無い＝403）。立っている間は編集できない
    const [refused, setRefused] = useState<string | null>(null);
    const [notice, setNotice] = useState<string | null>(null);
    const [tried, setTried] = useState(false);
    const mounted = useRef(true);
    useEffect(() => () => { mounted.current = false; }, []);
    const close = useCallback(() => setOpen(false), [setOpen]);
    useEscapeToClose(close, !busy);
    const dialogRef = useRef<HTMLDivElement | null>(null);
    useEffect(() => { dialogRef.current?.focus(); }, []);
    const titleId = useId();

    const load = useCallback(async () => {
        setLoading(true);
        try {
            const data = await workZonesApi.get(projectId);
            if (!mounted.current) return;
            setReport(data);
            setDraft(draftFromReport(data));
            setError(null);
        } catch (e) {
            if (mounted.current) setError(formatApiError(e, '工区の決めごとを読めませんでした'));
        } finally {
            if (mounted.current) setLoading(false);
        }
    }, [projectId]);
    useEffect(() => { void load(); }, [load]);

    const readOnly = approved || refused != null;
    // 読めていない時は保存させない（今の決めごとを見ないまま上書きしない）
    const canSave = !!report && !busy && !readOnly && !loading;
    const errors = useMemo(() => draftErrors(draft), [draft]);
    const options = useMemo(() => selectOptions(draft), [draft]);
    const set = (patch: Partial<WorkZoneDraft>) => { setDraft(d => ({ ...d, ...patch })); setNotice(null); };

    const save = async () => {
        setTried(true);
        if (!canSave || errors.length > 0) return;
        setBusy(true);
        setError(null);
        try {
            const data = await workZonesApi.put(projectId, bodyFromDraft(draft, '画面で拾う工区を選んだ'));
            if (!mounted.current) return;
            setReport(data);
            setDraft(draftFromReport(data));
            setNotice(SAVED_MESSAGE);
            toast.success(SAVED_MESSAGE);
            bumpReadiness();
            // 画面の合計（積算の結果）を読み直す。合計は選んだ範囲だけになる（部材は計算し直さない）
            void fetchCalculation(projectId);
        } catch (e) {
            if (!mounted.current) return;
            setError(formatApiError(e, '拾う工区を保存できませんでした'));
            if (statusOf(e) === 409) setRefused('確定済みの案件なので変えられません');
            else if (statusOf(e) === 403) setRefused('拾う工区を決める権限がありません');
        } finally {
            if (mounted.current) setBusy(false);
        }
    };

    const configured = !!report?.configured;
    const split = report?.split ?? null;
    const status = !report ? null : !configured ? '工区を分けていません'
        : report.answered ? '答え済み' : '答えが要ります（今の値で仮に合計を出しています）';
    const field = 'w-full rounded border border-gray-600 bg-gray-950 px-2 py-1 text-gray-100 disabled:opacity-60';

    return (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
            <div ref={dialogRef} role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1}
                data-testid="work-zone-dialog"
                className="flex max-h-[90vh] w-full max-w-6xl flex-col rounded-lg border border-gray-700 bg-gray-900 text-[13px] text-gray-100 shadow-2xl outline-none">
                <header className="flex items-start gap-3 border-b border-gray-700 px-5 py-3">
                    <div className="min-w-0 flex-1">
                        <h2 id={titleId} className="text-base font-bold">拾う工区（施工の範囲）</h2>
                        <p className="mt-0.5 leading-relaxed text-gray-300">
                            施工業者が分かれる現場では、最初に拾う範囲を決めます。範囲の外の部材は合計に入れず、
                            境をまたぐ部材は境で切って分けます（部材の数量そのものは変えません）。
                        </p>
                    </div>
                    {status && (
                        <span data-testid="work-zone-status"
                            className={`mt-0.5 shrink-0 rounded border px-2 py-0.5 ${report?.answered || !configured
                                ? 'border-emerald-800 text-emerald-300' : 'border-amber-600 text-amber-200'}`}>
                            {status}
                        </span>
                    )}
                    <button type="button" onClick={close} disabled={busy} aria-label="拾う工区の画面を閉じる"
                        className="px-1 text-gray-400 hover:text-gray-100 disabled:opacity-40">✕</button>
                </header>

                <div className="grid min-h-0 flex-1 grid-cols-[minmax(0,1.1fr)_minmax(0,1fr)] gap-5 overflow-y-auto px-5 py-4">
                    <section aria-label="問い" className="flex flex-col gap-3">
                        {loading && !report && <p className="text-gray-400">読み込み中…</p>}
                        {report && (report.texts ? (
                            <p className="rounded border border-sky-800 bg-sky-950/40 px-3 py-2 leading-relaxed"
                                data-testid="work-zone-question">{report.texts.question}</p>
                        ) : configured ? (
                            <p role="alert" className="text-amber-200">
                                工区の決めごとが読めません（{report.errors.join('・')}）。合計は両方のままです。右の欄で境を決め直してください
                            </p>
                        ) : (
                            <p className="leading-relaxed text-gray-300" data-testid="work-zone-none">
                                この現場には工区の決めごとがありません（全部を拾っています）。施工業者が分かれる現場だけ、
                                右の欄に工区わけの図の境を入れてください。
                            </p>
                        ))}
                        {report?.source && (
                            <p className="text-gray-300" data-testid="work-zone-source">{report.source}</p>
                        )}
                        <fieldset disabled={readOnly || busy} className="flex flex-col gap-1">
                            <legend className="mb-1 font-bold">拾うのはどちらですか</legend>
                            {options.map(o => (
                                <label key={o.value} className="flex items-center gap-2">
                                    <input type="radio" name="work-zone-selected" value={o.value}
                                        checked={draft.selected === o.value} onChange={() => set({ selected: o.value })} />
                                    {o.label}
                                </label>
                            ))}
                        </fieldset>
                        <fieldset disabled={readOnly || busy} className="flex flex-col gap-1">
                            <legend className="mb-1 font-bold">境の線の上の部材はどう扱いますか</legend>
                            {STRADDLE_OPTIONS.map(o => (
                                <label key={o.value} className="flex items-center gap-2">
                                    <input type="radio" name="work-zone-straddle" value={o.value}
                                        checked={draft.straddle === o.value} onChange={() => set({ straddle: o.value })} />
                                    {o.label}
                                </label>
                            ))}
                            <p className="text-gray-400">現場の取り決めで違う時は、今は部材ごとに数量を直してください</p>
                        </fieldset>
                        {split && (
                            <table className="w-full border-collapse text-left" data-testid="work-zone-subtotals">
                                <caption className="mb-1 text-left font-bold">工区ごとの小計（型枠の面積）</caption>
                                <thead className="text-gray-400">
                                    <tr><th className="py-0.5">範囲</th><th>面積</th><th>部材</th><th>うち境で分けた分</th></tr>
                                </thead>
                                <tbody>
                                    {split.zones.map(z => (
                                        <tr key={z.name} className="border-t border-gray-800">
                                            <td className="py-0.5">{zoneLabel(z.name)}</td><td>{areaText(z.area_m2)}</td>
                                            <td>{z.members}</td><td>{areaText(z.share_area_m2)}</td>
                                        </tr>
                                    ))}
                                    <tr className="border-t border-gray-800">
                                        <td className="py-0.5">境をまたぐ部材</td><td>{areaText(split.straddle.area_m2)}</td>
                                        <td>{split.straddle.members}</td><td>—</td>
                                    </tr>
                                    {split.unplaced.members > 0 && (
                                        <tr className="border-t border-gray-800 text-amber-200">
                                            <td className="py-0.5">位置が読めない部材（全部を仮で入れる）</td>
                                            <td>{areaText(split.unplaced.area_m2)}</td><td>{split.unplaced.members}</td><td>—</td>
                                        </tr>
                                    )}
                                    <tr className="border-t border-gray-700 font-bold">
                                        <td className="py-0.5">両方</td><td>{areaText(split.both.area_m2)}</td>
                                        <td>{split.both.members}</td><td>—</td>
                                    </tr>
                                </tbody>
                            </table>
                        )}
                    </section>

                    <section aria-label="工区の境" className="flex flex-col gap-2">
                        <h3 className="font-bold">工区の境（工区わけの図から）</h3>
                        <fieldset disabled={readOnly || busy} className="grid grid-cols-2 gap-2">
                            <label className="flex flex-col gap-0.5">境の通り芯の向き
                                <select className={field} value={draft.axis}
                                    onChange={e => set({ axis: e.target.value === 'Y' ? 'Y' : 'X' })}>
                                    <option value="X">X 通り（縦の線）</option>
                                    <option value="Y">Y 通り（横の線）</option>
                                </select>
                            </label>
                            <label className="flex flex-col gap-0.5">境の通り芯
                                <input className={field} value={draft.grid} placeholder="例: X7"
                                    onChange={e => set({ grid: e.target.value })} />
                            </label>
                            <label className="flex flex-col gap-0.5">1 つ目の工区の名前
                                <input className={field} value={draft.firstName}
                                    onChange={e => set({ firstName: e.target.value })} />
                            </label>
                            <label className="flex flex-col gap-0.5">その側にある通り芯
                                <input className={field} value={draft.firstToward} placeholder="例: X8"
                                    onChange={e => set({ firstToward: e.target.value })} />
                            </label>
                            <label className="flex flex-col gap-0.5">2 つ目の工区の名前
                                <input className={field} value={draft.secondName}
                                    onChange={e => set({ secondName: e.target.value })} />
                            </label>
                            <label className="flex flex-col gap-0.5">その側にある通り芯
                                <input className={field} value={draft.secondToward} placeholder="例: X6"
                                    onChange={e => set({ secondToward: e.target.value })} />
                            </label>
                        </fieldset>
                        <p className="leading-relaxed text-gray-400">
                            境の向きは通り芯の名前で決めます（図面の座標の正負には依りません）。
                        </p>
                        {tried && errors.length > 0 && (
                            <ul role="alert" className="list-disc pl-5 text-amber-200" data-testid="work-zone-errors">
                                {errors.map(e => <li key={e}>{e}</li>)}
                            </ul>
                        )}
                        {error && <p role="alert" className="text-red-300">{error}</p>}
                        {readOnly && (
                            <p className="text-gray-400">{refused ?? '確定済みの案件なので変えられません'}</p>
                        )}
                        {!loading && !report && <p className="text-gray-400">読めるまで保存できません（閉じて開き直してください）</p>}
                        {notice && <p className="text-emerald-300" data-testid="work-zone-notice">{notice}</p>}
                    </section>
                </div>

                <footer className="flex items-center justify-end gap-2 border-t border-gray-700 px-5 py-3">
                    <button type="button" onClick={close} disabled={busy}
                        className="rounded border border-gray-600 px-3 py-1 text-gray-200 hover:bg-gray-800 disabled:opacity-40">
                        閉じる
                    </button>
                    <button type="button" onClick={() => void save()} disabled={!canSave}
                        className="rounded border border-sky-600 bg-sky-900/60 px-3 py-1 text-sky-100 hover:bg-sky-800 disabled:opacity-40">
                        {busy ? '保存中…' : 'この範囲で拾う'}
                    </button>
                </footer>
            </div>
        </div>
    );
}
