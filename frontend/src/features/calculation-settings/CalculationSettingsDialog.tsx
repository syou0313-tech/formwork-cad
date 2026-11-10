/**
 * 積算の設定（2026-11-11）
 *
 * 案件ごとに選ぶ 4 つの扱い（構造の種類・同じ種類の部材が交わる所・基礎梁と柱の取り合い・
 * 別の階に登録した部材との重なり・接続）を 1 画面で選ぶ。文言は帳票（calculation_constants の
 * QUANTITY_OPTION_TITLES・_LABELS）とそろえる。既定は公共建築数量積算基準どおりで、
 * 既定の選択肢には「既定（基準どおり）」の印を付ける。
 *
 * - 保存は今の値と違うキーだけを送る（PUT /api/projects/{id} の settings は浅い上書き）
 * - 「既定に戻す」は null を送る（サーバーがそのキーを既定に戻す）
 * - 保存できたら要再計算の印をすぐ読み直す（印はサーバーが立てる）。数量が変わるのは次の積算から
 * - 承認（確定）済みの案件はサーバーが 409 で断る。理由をそのまま見せ、編集できなくする
 *
 * 開くのはヘッダーの「その他」・積算準備のチップ・次の一手。開閉はストアが持つ。
 */
'use client';

import React, { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { toast } from 'sonner';
import { formatApiError } from '@/constants/errorMessages';
import { useEscapeToClose } from '@/hooks/useEscapeToClose';
import { projectsApi, readinessApi, type CalculationSettingsReport } from '@/services/api';
import { useProjectStore } from '@/store/useProjectStore';
import {
    CALCULATION_SETTINGS, changedSettings, isChoice, resetSettings, resolveCalculationSettings,
    settingsDifferentFromDefault,
    type CalculationSettingDefinition, type CalculationSettingsDraft, type CalculationSettingValue,
} from './calculationSettings';

export const SAVED_MESSAGE = '積算の設定を保存しました。次の積算から反映されます';
export const RESET_MESSAGE = '積算の設定を既定（基準どおり）に戻しました。次の積算から反映されます';

export const CalculationSettingsDialog: React.FC = () => {
    const open = useProjectStore(s => s.calculationSettingsOpen);
    const projectId = useProjectStore(s => s.currentProject?.id);
    if (!open || !projectId) return null;
    // 案件が変わったら作り直す（前の案件の読み込みや入力を持ち越さない）
    return <CalculationSettingsDialogBody key={projectId} projectId={projectId} />;
};

function statusOf(error: unknown): number | undefined {
    return (error as { response?: { status?: number } } | null | undefined)?.response?.status;
}

function CalculationSettingsDialogBody({ projectId }: { projectId: string }) {
    const raw = useProjectStore(s => s.currentProject?.settings) as Record<string, unknown> | undefined;
    const setOpen = useProjectStore(s => s.setCalculationSettingsOpen);
    const refreshProjectStatus = useProjectStore(s => s.refreshProjectStatus);
    const bumpReadiness = useProjectStore(s => s.bumpReadiness);

    const [report, setReport] = useState<CalculationSettingsReport | undefined>(undefined);
    const [loading, setLoading] = useState(true);
    const [draft, setDraft] = useState<CalculationSettingsDraft>({});
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<string | null>(null);
    // サーバーに 409 で断られた（承認済みなど）。画面の settings が古くても編集を止める
    const [refused, setRefused] = useState(false);
    const [notice, setNotice] = useState<string | null>(null);
    const mounted = useRef(true);
    useEffect(() => () => { mounted.current = false; }, []);

    const close = useCallback(() => setOpen(false), [setOpen]);
    // 保存の途中は閉じない（結果を伝えられなくなる）
    useEscapeToClose(close, !busy);

    const dialogRef = useRef<HTMLDivElement | null>(null);
    useEffect(() => { dialogRef.current?.focus(); }, []);

    const load = useCallback(async () => {
        try {
            const data = await readinessApi.get(projectId);
            const item = data?.items?.find(candidate => candidate.key === 'calculation_settings');
            if (mounted.current) setReport(item?.settings);
        } catch {
            // 読めない時は案件の settings で出す（保存はサーバーが検査する）
            if (mounted.current) setReport(undefined);
        } finally {
            if (mounted.current) setLoading(false);
        }
    }, [projectId]);
    useEffect(() => { void load(); }, [load]);

    const state = useMemo(() => resolveCalculationSettings(report, raw), [report, raw]);
    const approved = raw?.status === 'approved';
    const readOnly = approved || refused;
    const changes = changedSettings(state, draft);
    const changedCount = Object.keys(changes).length;
    const reset = resetSettings(state, raw);
    const resetCount = Object.keys(reset).length;
    const different = settingsDifferentFromDefault(state);

    const save = async (payload: Record<string, CalculationSettingValue | null>, message: string) => {
        if (busy || readOnly || Object.keys(payload).length === 0) return;
        setBusy(true);
        setError(null);
        setNotice(null);
        try {
            await projectsApi.update(projectId, { settings: payload });
        } catch (e) {
            if (!mounted.current) return;
            setError(formatApiError(e, '積算の設定を保存できませんでした'));
            if (statusOf(e) === 409) {
                // 承認済みなどで変えられない。状態を読み直し、選び直させない
                setRefused(true);
                setDraft({});
                void refreshProjectStatus();
            }
            setBusy(false);
            return;
        }
        // 要再計算の印をすぐ出す（印はサーバーが立てる。画面は読み直すだけ）
        await refreshProjectStatus();
        bumpReadiness();
        toast.success(message);
        if (!mounted.current) return;
        setDraft({});
        await load();
        if (!mounted.current) return;
        setNotice(message);
        setBusy(false);
    };

    const choose = (definition: CalculationSettingDefinition, value: CalculationSettingValue) => {
        setNotice(null);
        setDraft(current => ({ ...current, [definition.key]: value }));
    };

    const titleId = useId();
    const leadId = useId();

    let statusText: string;
    if (loading) statusText = '今の設定を読み込んでいます…';
    else if (changedCount > 0) statusText = `変更 ${changedCount} 件はまだ保存していません。保存すると数量が「要再計算」になり、次の積算から反映されます`;
    else if (notice) statusText = notice;
    else if (different.length === 0) statusText = 'すべて既定（基準どおり）です';
    else statusText = `既定と違う扱い ${different.length} 件で計算します（${different.map(d => d.title).join('・')}）`;

    return (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
            <div
                ref={dialogRef}
                role="dialog"
                aria-modal="true"
                aria-labelledby={titleId}
                aria-describedby={leadId}
                tabIndex={-1}
                data-testid="calculation-settings-dialog"
                className="flex max-h-[92vh] w-full max-w-5xl flex-col rounded-lg border border-gray-700 bg-gray-900 text-gray-100 shadow-2xl outline-none"
            >
                <header className="flex items-start gap-3 border-b border-gray-700 px-5 py-3">
                    <div className="min-w-0 flex-1">
                        <h2 id={titleId} className="text-base font-bold">積算の設定</h2>
                        <p id={leadId} className="mt-0.5 text-xs leading-relaxed text-gray-300">
                            この案件の数え方を選びます。既定は公共建築数量積算基準どおりです。
                            図面や建物の条件で基準の既定が当てはまらない時だけ変えてください。
                        </p>
                    </div>
                    <button type="button" onClick={close} disabled={busy} aria-label="積算の設定を閉じる"
                        className="px-1 text-gray-400 hover:text-gray-100 disabled:opacity-40">✕</button>
                </header>

                {readOnly && (
                    <p role="note" className="border-b border-gray-700 bg-amber-950/40 px-5 py-2 text-xs text-amber-200">
                        {approved
                            ? 'この案件は承認（確定）済みのため、積算の設定は変えられません。変えるには先に承認を取り消してください。'
                            : 'この案件の積算の設定は今は変えられません（理由は下に出ています）。'}
                    </p>
                )}

                <div className="min-h-0 flex-1 divide-y divide-gray-800 overflow-y-auto">
                    {CALCULATION_SETTINGS.map(definition => {
                        const saved = state[definition.key];
                        const selected = draft[definition.key] !== undefined ? draft[definition.key] : saved.value;
                        const pending = definition.key in changes;
                        const differs = saved.value !== saved.default;
                        const headingId = `${titleId}-${definition.key}`;
                        return (
                            <section key={definition.key} aria-labelledby={headingId} className="px-5 py-3">
                                <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                                    <h3 id={headingId} className="text-sm font-bold">{definition.title}</h3>
                                    {differs && !pending && (
                                        <span className="text-[11px] font-medium text-amber-300">既定と違う扱いで計算しています</span>
                                    )}
                                    {pending && (
                                        <span className="text-[11px] font-medium text-sky-300">保存前の変更</span>
                                    )}
                                </div>
                                <p className="mt-0.5 text-xs leading-relaxed text-gray-300">
                                    {definition.explanation}
                                    <span className="text-gray-400">（{definition.reference}）</span>
                                </p>
                                {!isChoice(definition, saved.value) && (
                                    <p className="mt-1 text-[11px] text-amber-300">
                                        保存されている値（{String(saved.value)}）はこの画面の選択肢にありません。選び直して保存してください。
                                    </p>
                                )}
                                <div role="radiogroup" aria-labelledby={headingId} className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
                                    {definition.choices.map(choice => {
                                        const checked = selected === choice.value;
                                        const isDefault = choice.value === saved.default;
                                        const disabled = readOnly || busy || loading;
                                        return (
                                            <label key={String(choice.value)}
                                                className={`flex items-center gap-2 rounded border px-3 py-2 text-sm transition-colors
                                                    ${checked ? 'border-amber-400 bg-amber-400/10 text-gray-50' : 'border-gray-700 text-gray-200'}
                                                    ${disabled ? 'cursor-not-allowed opacity-60' : 'cursor-pointer hover:border-gray-500'}`}>
                                                <input
                                                    type="radio"
                                                    name={`calculation-setting-${definition.key}`}
                                                    value={String(choice.value)}
                                                    checked={checked}
                                                    disabled={disabled}
                                                    onChange={() => choose(definition, choice.value)}
                                                    className="accent-amber-400"
                                                />
                                                <span className="min-w-0 flex-1">{choice.label}</span>
                                                {isDefault && (
                                                    <span className="shrink-0 rounded border border-emerald-700 bg-emerald-950/60 px-1.5 py-0.5 text-[10px] text-emerald-200">
                                                        既定（基準どおり）
                                                    </span>
                                                )}
                                            </label>
                                        );
                                    })}
                                </div>
                            </section>
                        );
                    })}
                </div>

                <footer className="flex flex-wrap items-center gap-3 border-t border-gray-700 px-5 py-3">
                    <div className="min-w-0 flex-1 text-xs">
                        <p role="status" className={changedCount > 0 ? 'text-sky-200' : notice ? 'text-emerald-300' : 'text-gray-300'}>
                            {statusText}
                        </p>
                        {error && <p role="alert" className="mt-1 text-red-300">{error}</p>}
                    </div>
                    <button
                        type="button"
                        onClick={() => void save(reset, RESET_MESSAGE)}
                        disabled={readOnly || busy || loading || resetCount === 0}
                        title={resetCount === 0 ? 'すでに既定（基準どおり）です' : '4 つの設定をすべて基準どおりの既定に戻して保存します'}
                        className="rounded border border-gray-600 px-3 py-1.5 text-xs text-gray-200 hover:bg-gray-800 disabled:cursor-not-allowed disabled:opacity-40"
                    >
                        既定に戻す
                    </button>
                    <button type="button" onClick={close} disabled={busy}
                        className="rounded bg-gray-800 px-3 py-1.5 text-xs text-gray-200 hover:bg-gray-700 disabled:opacity-40">
                        閉じる
                    </button>
                    <button
                        type="button"
                        onClick={() => void save(changes, SAVED_MESSAGE)}
                        disabled={readOnly || busy || loading || changedCount === 0}
                        className="rounded bg-emerald-700 px-4 py-1.5 text-sm font-bold text-white hover:bg-emerald-600 disabled:cursor-not-allowed disabled:opacity-40"
                    >
                        {busy ? '保存しています…' : '保存する'}
                    </button>
                </footer>
            </div>
        </div>
    );
}
