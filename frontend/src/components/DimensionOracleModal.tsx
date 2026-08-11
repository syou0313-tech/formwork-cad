'use client';

/**
 * 寸法オラクル照合モーダル（S7・2026-08-06）
 *
 * CAD原図（JWW/DXF）の寸法文字と、入力済みの通り芯スパンを突合し、
 * 「入力にあるが図面に無い」値＝誤読の有力候補を挙げる。
 * 実案件で通り芯7箇所の誤読（25〜50mm）を検出できた唯一の方法の製品化。
 * 検出=機械／判断=人間（自動修正はしない）／再計算=幾何。
 */
import React, { useRef, useState } from 'react';
import { toast } from 'sonner';
import { useProjectStore } from '@/store/useProjectStore';
import { dimensionOracleApi } from '@/services/api';
import { useEscapeToClose } from '@/hooks/useEscapeToClose';

interface NearestValue {
    value_mm: number;
    occurrences: number;
    diff_mm: number;
}

interface CandidateRow {
    axis: string;
    from_label: string;
    to_label: string;
    value_mm: number;
    floors: string[];
    kind: string;
    occurrences: number;
    nearest?: NearestValue[];
}

interface OracleResult {
    meta: { format: string; text_count: number; dim_value_count: number };
    candidate_count: number;
    matched: CandidateRow[];
    entered_not_in_cad: CandidateRow[];
    cad_only_candidates: { value_mm: number; occurrences: number }[];
    caveat: string;
}

const fmt = (mm: number) => mm.toLocaleString();

export const DimensionOracleModal: React.FC<{ onClose: () => void }> = ({ onClose }) => {
    // Esc で閉じる（2026-08-11 UX検査: 11モーダル中1つしか対応していなかった）
    useEscapeToClose(onClose);

    const { currentProject } = useProjectStore();
    const [result, setResult] = useState<OracleResult | null>(null);
    const [fileName, setFileName] = useState<string>('');
    const [busy, setBusy] = useState(false);
    const fileRef = useRef<HTMLInputElement>(null);

    const runCheck = async (file: File) => {
        if (!currentProject) return;
        setBusy(true);
        setFileName(file.name);
        try {
            const data = await dimensionOracleApi.check(currentProject.id, file);
            setResult(data);
            if (data.entered_not_in_cad.length === 0) {
                toast.success('入力済みスパンは全て図面の寸法文字と一致しました');
            } else {
                toast.warning(`図面に無い入力値が ${data.entered_not_in_cad.length} 件あります（誤読の可能性）`);
            }
        } catch (e: unknown) {
            const err = e as { response?: { data?: { error?: { message?: string } } } };
            toast.error(err.response?.data?.error?.message || '照合に失敗しました');
            setResult(null);
        } finally {
            setBusy(false);
        }
    };

    return (
        <div className="fixed inset-0 bg-black/60 z-50 flex items-center justify-center p-4"
            onClick={onClose}>
            <div className="bg-gray-900 border border-gray-700 rounded-lg shadow-xl w-full max-w-5xl max-h-[88vh] flex flex-col"
                onClick={(e) => e.stopPropagation()}>
                <div className="flex items-center justify-between p-4 border-b border-gray-700">
                    <h2 className="text-lg font-bold text-white">📏 寸法照合（CAD原図と突き合わせ）</h2>
                    <button onClick={onClose} className="text-gray-400 hover:text-white text-xl">✕</button>
                </div>

                <div className="p-4 space-y-3 overflow-y-auto">
                    <div className="flex items-center gap-3">
                        <input
                            ref={fileRef}
                            type="file"
                            accept=".jww,.dxf"
                            className="hidden"
                            onChange={(e) => {
                                const f = e.target.files?.[0];
                                if (f) runCheck(f);
                                e.target.value = '';
                            }}
                        />
                        <button
                            onClick={() => fileRef.current?.click()}
                            disabled={busy}
                            className="px-4 py-2 text-sm rounded bg-blue-600 hover:bg-blue-500 disabled:opacity-50 text-white font-medium">
                            {busy ? '照合中…' : 'CADファイルを選んで照合（JWW / DXF）'}
                        </button>
                        <span className="text-sm text-gray-400">
                            {fileName ? `対象: ${fileName}` : '図面のCADデータ（Jw_cadの .jww か DXF）を選ぶと、入力済みの通り芯スパンと突き合わせます'}
                        </span>
                    </div>

                    {result && (
                        <>
                            <div className="text-xs text-gray-400">
                                {result.meta.format.toUpperCase()} から文字 {result.meta.text_count.toLocaleString()} 件
                                ／ 寸法値 {result.meta.dim_value_count} 種を抽出
                                ・照合候補（隣接スパン＋全長） {result.candidate_count} 件
                            </div>

                            {/* 結果3面を横並び（1画面で全体が見える）。モバイル幅のみ縦積みに退避 */}
                            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                                {/* 誤読候補（主役） */}
                                <div className="border border-red-800 rounded bg-red-950/20">
                                    <div className="px-3 py-2 border-b border-red-800 text-sm font-bold text-red-300">
                                        ⚠ 図面に無い入力値 {result.entered_not_in_cad.length} 件（誤読の可能性）
                                    </div>
                                    <div className="p-2 space-y-2 max-h-[46vh] overflow-y-auto">
                                        {result.entered_not_in_cad.length === 0 && (
                                            <div className="text-sm text-green-400 px-2 py-1">なし ✓</div>
                                        )}
                                        {result.entered_not_in_cad.map((r, i) => (
                                            <div key={i} className="text-sm bg-gray-800/70 rounded px-2 py-1.5">
                                                <div className="text-red-300 font-mono font-bold">
                                                    {r.axis}軸 {r.from_label}–{r.to_label}　{fmt(r.value_mm)}
                                                </div>
                                                <div className="text-xs text-gray-400">階: {r.floors.join('・')}</div>
                                                {(r.nearest?.length ?? 0) > 0 && (
                                                    <div className="text-xs text-amber-300 mt-0.5">
                                                        図面の近い値: {r.nearest!.map(n =>
                                                            `${fmt(n.value_mm)}（${n.occurrences}回・${n.diff_mm > 0 ? '+' : ''}${n.diff_mm}mm）`
                                                        ).join(' / ')}
                                                    </div>
                                                )}
                                            </div>
                                        ))}
                                    </div>
                                </div>

                                {/* 一致 */}
                                <div className="border border-gray-700 rounded">
                                    <div className="px-3 py-2 border-b border-gray-700 text-sm font-bold text-green-300">
                                        ✓ 図面と一致 {result.matched.length} 件
                                    </div>
                                    <div className="p-2 space-y-1 max-h-[46vh] overflow-y-auto">
                                        {result.matched.map((r, i) => (
                                            <div key={i} className="text-sm text-gray-300 font-mono px-2">
                                                {r.axis}軸 {r.from_label}–{r.to_label}　{fmt(r.value_mm)}
                                                <span className="text-xs text-gray-500">（{r.occurrences}回）</span>
                                            </div>
                                        ))}
                                    </div>
                                </div>

                                {/* 図面のみ */}
                                <div className="border border-gray-700 rounded">
                                    <div className="px-3 py-2 border-b border-gray-700 text-sm font-bold text-gray-300">
                                        図面にあるが入力に無い寸法（参考）
                                    </div>
                                    <div className="p-2 space-y-1 max-h-[46vh] overflow-y-auto">
                                        {result.cad_only_candidates.map((r, i) => (
                                            <div key={i} className="text-sm text-gray-400 font-mono px-2">
                                                {fmt(r.value_mm)}
                                                <span className="text-xs text-gray-500">（{r.occurrences}回）</span>
                                            </div>
                                        ))}
                                    </div>
                                </div>
                            </div>

                            <div className="text-xs text-gray-500 border border-gray-800 rounded px-3 py-2">
                                {result.caveat}
                            </div>
                        </>
                    )}
                </div>

                <div className="p-4 border-t border-gray-700 flex justify-end">
                    <button onClick={onClose}
                        className="px-4 py-2 text-sm rounded bg-secondary hover:bg-border text-gray-200">
                        閉じる
                    </button>
                </div>
            </div>
        </div>
    );
};
