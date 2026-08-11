'use client';

/**
 * 実績照合モーダル（2026-07-29 フェーズ3-1）
 *
 * 檀社長の過去の拾い実績（内訳書の数量）を行別に入力し、
 * システム採用値との差分%と ±3% 合否を表示する。
 * ±3% はロードマップの受入基準（100点の定義）そのもの。
 */
import React, { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { useProjectStore } from '@/store/useProjectStore';
import { accuracyApi } from '@/services/api';
import { formatApiError } from '@/constants/errorMessages';
import { useEscapeToClose } from '@/hooks/useEscapeToClose';

interface Row {
    label: string;
    system: number;
    actual: number | null;
    diff?: number;
    diff_pct?: number;
    within_3pct?: boolean;
}

interface Report {
    rows: Row[];
    checked_count: number;
    ok_count: number;
    total_within_3pct: boolean | null;
}

export const AccuracyCheckModal: React.FC<{ onClose: () => void }> = ({ onClose }) => {
    // Esc で閉じる（2026-08-11 UX検査: 11モーダル中1つしか対応していなかった）
    useEscapeToClose(onClose);

    const { currentProject } = useProjectStore();
    const [report, setReport] = useState<Report | null>(null);
    const [draft, setDraft] = useState<Record<string, string>>({});
    const [busy, setBusy] = useState(false);

    const load = async () => {
        if (!currentProject) return;
        try {
            const data = await accuracyApi.get(currentProject.id);
            setReport(data);
            const d: Record<string, string> = {};
            for (const r of data.rows) d[r.label] = r.actual != null ? String(r.actual) : '';
            setDraft(d);
        } catch (e) {
            // 2026-08-03 段階4 是正: この API は「閲覧するたびに再計算して DB を
            // 書き換える」経路をやめ、保存値を読むだけになった。未計算の案件は
            // 409（PROJECT_NOT_CALCULATED）で、本文に「何をすれば直るか」が入る。
            // 汎用文言に潰すと、その案内が画面に届かない
            toast.error(formatApiError(e));
        }
    };
    useEffect(() => { load(); }, [currentProject?.id]);  // eslint-disable-line react-hooks/exhaustive-deps

    const save = async () => {
        if (!currentProject || !report) return;
        setBusy(true);
        try {
            const actuals: Record<string, number | null> = {};
            for (const r of report.rows) {
                const v = draft[r.label];
                actuals[r.label] = v === '' || v == null ? null : parseFloat(v);
                if (actuals[r.label] != null && Number.isNaN(actuals[r.label])) {
                    toast.error(`数値を確認してください: ${r.label}`);
                    setBusy(false);
                    return;
                }
            }
            const data = await accuracyApi.put(currentProject.id, actuals);
            setReport(data);
            toast.success('実績を保存して照合しました');
        } catch (e: any) {
            toast.error(e.response?.data?.detail || '保存に失敗しました');
        } finally {
            setBusy(false);
        }
    };

    return (
        <div className="fixed inset-0 bg-black/60 z-50 flex items-center justify-center p-4"
            onClick={onClose}>
            <div className="bg-gray-900 border border-gray-700 rounded-lg shadow-xl w-full max-w-2xl max-h-[85vh] flex flex-col"
                onClick={(e) => e.stopPropagation()}>
                <div className="flex items-center justify-between p-4 border-b border-gray-700">
                    <h2 className="text-lg font-bold text-white">📐 実績照合（±3% 判定）</h2>
                    <button onClick={onClose} className="text-gray-400 hover:text-white text-xl">✕</button>
                </div>
                <div className="p-4 space-y-3 overflow-y-auto">
                    <p className="text-sm text-gray-300">
                        過去に手拾いした実績数量（m²）を入力すると、システムの数量との差を判定します。
                        全部でなく「合計」だけの入力でも判定できます。
                    </p>
                    {report?.total_within_3pct != null && (
                        <div className={`px-3 py-2 rounded text-sm font-bold ${report.total_within_3pct
                            ? 'bg-green-900/50 text-green-300 border border-green-700'
                            : 'bg-red-900/50 text-red-300 border border-red-700'}`}>
                            合計の判定: {report.total_within_3pct ? '±3% 以内 ✓' : '±3% を超過 ✗'}
                            （照合 {report.checked_count} 行中 {report.ok_count} 行が合格）
                        </div>
                    )}
                    <table className="w-full text-sm">
                        <thead>
                            <tr className="text-left text-gray-400 border-b border-gray-600">
                                <th className="py-1.5">項目</th>
                                <th className="py-1.5 text-right">システム(m²)</th>
                                <th className="py-1.5 text-right w-32">実績(m²)</th>
                                <th className="py-1.5 text-right w-24">差</th>
                            </tr>
                        </thead>
                        <tbody>
                            {(report?.rows ?? []).map(r => (
                                <tr key={r.label}
                                    className={`border-b border-gray-700/60 ${r.label === '合計' ? 'font-bold bg-gray-800/60' : ''}`}>
                                    <td className="py-1.5 text-gray-200">{r.label}</td>
                                    <td className="py-1.5 text-right text-gray-300">{r.system}</td>
                                    <td className="py-1.5 text-right">
                                        <input
                                            inputMode="decimal"
                                            value={draft[r.label] ?? ''}
                                            onChange={(e) => setDraft({ ...draft, [r.label]: e.target.value })}
                                            placeholder="未入力"
                                            className="w-28 px-2 py-1 bg-gray-800 border border-gray-600 rounded text-right"
                                        />
                                    </td>
                                    <td className={`py-1.5 text-right ${r.within_3pct == null ? 'text-gray-500'
                                        : r.within_3pct ? 'text-green-400' : 'text-red-400'}`}>
                                        {r.diff_pct != null ? `${r.diff_pct > 0 ? '+' : ''}${r.diff_pct}%` : '—'}
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
                <div className="p-4 border-t border-gray-700 flex justify-end gap-2">
                    <button onClick={onClose}
                        className="px-4 py-2 text-sm rounded bg-secondary hover:bg-border text-gray-200">
                        閉じる
                    </button>
                    <button onClick={save} disabled={busy}
                        className="px-6 py-2 text-sm rounded bg-amber-600 hover:bg-amber-700 disabled:opacity-50 text-white font-medium">
                        {busy ? '照合中…' : '保存して照合'}
                    </button>
                </div>
            </div>
        </div>
    );
};
