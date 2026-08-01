'use client';

/**
 * 内訳書プレビュー（2026-07-30 フェーズ3-3 視覚トレーサビリティ）
 *
 * 出力Excelと同一の集計（backend の InternalBreakdownExportService.rows）を画面に出し、
 * 行をクリックするとその数量を作った部材が 2D/3D キャンバス上でハイライトされる。
 * 「この 103.58 m² は結局どの部材の合計なのか」を目で辿れる状態が、
 * 職人が ±3% を信じられる条件（ロードマップ 3-3）。
 *
 * 数量の出所が部材でない行（補助項目・金物手間）は traceable=false として
 * クリック不可・理由付きで明示する。辿れないものを辿れるように見せない。
 */
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { toast } from 'sonner';
import { breakdownApi, BreakdownSection } from '@/services/api';
import { useProjectStore } from '@/store/useProjectStore';

interface Props {
    /** 行の部材を部材一覧タブで絞り込んで見せる（呼び出し側でタブを切り替える） */
    onInspectMembers: (memberIds: string[]) => void;
}

export const BreakdownPanel: React.FC<Props> = ({ onInspectMembers }) => {
    const { currentProject, currentFloorId, selectedMemberIds, setSelection } = useProjectStore();
    const [sections, setSections] = useState<BreakdownSection[]>([]);
    const [total, setTotal] = useState<number | null>(null);
    // 金額が出ない行の数（Excel 冒頭サマリと同じ数＝単価未登録＋単価0円）。
    // 0 円で合計に入る取りこぼしを画面でも見せる
    const [missingPriceCount, setMissingPriceCount] = useState(0);
    const [isLoading, setIsLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const load = useCallback(async () => {
        if (!currentProject) return;
        setIsLoading(true);
        setError(null);
        try {
            const data = await breakdownApi.rows(currentProject.id);
            setSections(data.sections);
            setTotal(data.total_formwork);
            setMissingPriceCount(data.unit_price_missing_count ?? 0);
        } catch {
            // トーストは api インターセプタが出すため、ここは画面内の状態表示に徹する
            setError('内訳書の取得に失敗しました。積算を実行してから再読み込みしてください。');
        } finally {
            setIsLoading(false);
        }
    }, [currentProject]);

    useEffect(() => { load(); }, [load]);

    // 表示中の階に実在する部材ID。行ごとに作り直すと UACJ 級（1000部材）で
    // 行数×部材数の無駄が出るため、階が変わった時だけ作る
    const aliveIds = useMemo(() => {
        const floor = currentProject?.floors.find(f => f.id === currentFloorId);
        return new Set((floor?.members ?? []).filter(m => !m.is_deleted).map(m => m.id));
    }, [currentProject, currentFloorId]);

    /** 現在の階に実在する部材だけを選択対象にする（他階の部材はキャンバスに描かれない） */
    const idsOnCurrentFloor = useCallback(
        (memberIds: string[]) => memberIds.filter(id => aliveIds.has(id)),
        [aliveIds]);

    const handleRowClick = (memberIds: string[], label: string) => {
        const visible = idsOnCurrentFloor(memberIds);
        if (visible.length === 0) {
            toast.info(`「${label}」の部材は表示中の階にありません（他の階を選択してください）`);
            return;
        }
        setSelection(visible);
        const hidden = memberIds.length - visible.length;
        toast.success(
            hidden > 0
                ? `${visible.length}件をハイライトしました（他の階の${hidden}件を除く）`
                : `${visible.length}件の部材をハイライトしました`
        );
    };

    const selectedSet = new Set(selectedMemberIds);

    return (
        <div className="flex-1 overflow-auto bg-zinc-950">
            <div className="flex items-center justify-between px-3 py-2 border-b border-zinc-800 sticky top-0 bg-zinc-950 z-10">
                <div className="text-xs text-zinc-400">
                    出力する内訳書と同じ行です。行をクリックすると、その数量を作った部材が図面上で光ります。
                </div>
                <div className="flex items-center gap-3">
                    {missingPriceCount > 0 && (
                        <div
                            className="text-xs px-2 py-0.5 rounded bg-red-950/60 border border-red-800 text-red-200"
                            title="単価が未登録、または 0 円で登録されている行です。金額は 0 円として小計・合計に入ります"
                        >
                            ⚠ 単価未設定・0円 <span className="font-bold">{missingPriceCount}</span> 件（金額未計上）
                        </div>
                    )}
                    {total != null && (
                        <div className="text-xs text-zinc-300">
                            型枠合計 <span className="text-base font-bold text-accent">{total.toFixed(2)}</span> m²
                        </div>
                    )}
                    <button
                        onClick={load}
                        disabled={isLoading}
                        title="内訳書を再取得"
                        aria-label="内訳書を再取得"
                        className="p-1 hover:bg-zinc-800 rounded text-zinc-400 disabled:opacity-50"
                    >
                        🔄
                    </button>
                </div>
            </div>

            {error && (
                <div className="p-4 text-sm text-red-300">{error}</div>
            )}
            {!error && isLoading && sections.length === 0 && (
                <div className="p-4 text-sm text-zinc-500">読み込み中...</div>
            )}
            {!error && !isLoading && sections.length === 0 && (
                <div className="p-4 text-sm text-zinc-500">
                    内訳書の行がありません。「積算実行」を行うと数量が出ます。
                </div>
            )}

            <table className="w-full text-xs">
                <thead>
                    <tr className="text-zinc-500 border-b border-zinc-800">
                        <th className="text-left font-normal px-3 py-1.5 w-[22%]">名称</th>
                        <th className="text-left font-normal px-3 py-1.5 w-[26%]">品質・寸法</th>
                        <th className="text-right font-normal px-3 py-1.5 w-[12%]">数量</th>
                        <th className="text-left font-normal px-3 py-1.5 w-[6%]">単位</th>
                        <th className="text-right font-normal px-3 py-1.5 w-[10%]">単価</th>
                        <th className="text-left font-normal px-3 py-1.5">根拠</th>
                    </tr>
                </thead>
                <tbody>
                    {sections.map(sec => (
                        <React.Fragment key={sec.key}>
                            <tr className="bg-zinc-900">
                                <td colSpan={6} className="px-3 py-1 font-bold text-amber-200/90">
                                    {sec.title}
                                    {sec.unit_price_missing_count > 0 && (
                                        <span className="ml-2 font-normal text-red-300">
                                            （単価未設定・0円 {sec.unit_price_missing_count} 件）
                                        </span>
                                    )}
                                </td>
                            </tr>

                            {sec.rows.map((r, i) => {
                                const visible = r.traceable ? idsOnCurrentFloor(r.member_ids) : [];
                                const isActive = visible.length > 0
                                    && visible.every(id => selectedSet.has(id));
                                return (
                                    <tr
                                        key={`${sec.key}-${i}`}
                                        onClick={() => r.traceable
                                            && handleRowClick(r.member_ids, `${r.name} ${r.spec}`.trim())}
                                        className={`border-b border-zinc-800/60 ${r.traceable
                                            ? 'cursor-pointer hover:bg-blue-950/40'
                                            : 'text-zinc-500'} ${isActive ? 'bg-blue-900/40' : ''}`}
                                        title={r.traceable
                                            ? 'クリックでこの行の部材を図面上にハイライト'
                                            : 'この行は個別部材でなく合計から自動算出される項目です'}
                                    >
                                        <td className="px-3 py-1.5">{r.name}</td>
                                        <td className="px-3 py-1.5 text-zinc-400">{r.spec}</td>
                                        <td className="px-3 py-1.5 text-right font-mono">
                                            {typeof r.quantity === 'number' ? r.quantity.toFixed(2) : r.quantity}
                                        </td>
                                        <td className="px-3 py-1.5 text-zinc-400">{r.unit}</td>
                                        <td className="px-3 py-1.5 text-right font-mono text-zinc-400">
                                            {r.unit_price_missing ? (
                                                <span
                                                    className="px-1.5 py-0.5 rounded bg-red-950/60 border border-red-800 text-red-200 font-sans"
                                                    title={r.unit_price_note === '単価0円'
                                                        ? '単価マスタに 0 円が登録されています。この行の金額は 0 円で合計に入ります'
                                                        : '単価マスタ未登録。この行の金額は 0 円で合計に入ります'}
                                                >
                                                    {r.unit_price_note ?? '未設定'}
                                                </span>
                                            ) : (
                                                r.unit_price?.toLocaleString() ?? '—'
                                            )}
                                        </td>
                                        <td className="px-3 py-1.5">
                                            {r.traceable ? (
                                                <span className="flex items-center gap-2">
                                                    <span className="text-blue-300">部材 {r.member_ids.length} 件の合計</span>
                                                    <button
                                                        onClick={(e) => {
                                                            e.stopPropagation();
                                                            onInspectMembers(r.member_ids);
                                                        }}
                                                        className="px-1.5 py-0.5 bg-zinc-800 hover:bg-zinc-700 rounded text-zinc-300"
                                                        title="この行の部材を表で確認する"
                                                    >
                                                        📋 表で確認
                                                    </button>
                                                </span>
                                            ) : (
                                                <span className="text-zinc-600">自動算出（部材に紐づきません）</span>
                                            )}
                                        </td>
                                    </tr>
                                );
                            })}

                            {sec.subtotal != null && (
                                <tr className="bg-zinc-900/60 font-bold">
                                    <td className="px-3 py-1.5" colSpan={2}>{sec.title} 小計</td>
                                    <td className="px-3 py-1.5 text-right font-mono">{sec.subtotal.toFixed(2)}</td>
                                    <td className="px-3 py-1.5 text-zinc-400">{sec.subtotal_unit}</td>
                                    <td colSpan={2} />
                                </tr>
                            )}
                        </React.Fragment>
                    ))}
                </tbody>
            </table>
        </div>
    );
};
