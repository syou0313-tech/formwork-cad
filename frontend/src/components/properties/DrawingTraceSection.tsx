'use client';

/**
 * 図面出所セクション（2026-07-30 フェーズ3-3 視覚トレーサビリティ）
 *
 * 選択中の部材が「どの図面の何頁のどこから読まれた値か」を示し、
 * その場で図面と照合できる入口を出す。
 * 出所がない部材（手入力・DXF取込）は、辿れないことをそのまま表示する。
 */
import React, { useState } from 'react';
import { Member, useProjectStore } from '@/store/useProjectStore';
import { DrawingTraceModal } from '../DrawingTraceModal';

export const DrawingTraceSection: React.FC<{ member: Member }> = ({ member }) => {
    const { currentProject } = useProjectStore();
    const [isModalOpen, setModalOpen] = useState(false);

    const hasSource = !!(member.source_drawing_id && member.source_page);
    const bbox = member.source_bbox;
    type Dims = { width?: number; depth?: number; height?: number };
    const ai = member.ai_extracted as (Dims & { derived?: Dims }) | null | undefined;

    // 「人が直したか」は幾何処理が確定した値との差で判定する。
    // AI の読取値との差は、通り芯からのスパン導出や階高の適用でも生じるため
    // 修正の印にならない（旧レコードは derived が無いので従来どおり ai 自体を使う）。
    const confirmed: Dims | undefined = ai?.derived ?? ai ?? undefined;
    const edited = !!confirmed && (
        (confirmed.width != null && Math.abs((member.width ?? 0) - confirmed.width) > 0.0005) ||
        (confirmed.depth != null && Math.abs((member.depth ?? 0) - confirmed.depth) > 0.0005) ||
        (confirmed.height != null && Math.abs((member.height ?? 0) - confirmed.height) > 0.0005)
    );

    const imageUrl = currentProject && hasSource
        ? `/api/projects/${currentProject.id}/drawings/${member.source_drawing_id}/pages/${member.source_page}/image`
        : null;

    return (
        <div className="p-4 border-b border-border">
            <h4 className="text-xs text-gray-400 uppercase tracking-wider mb-2">図面の出所</h4>

            {!hasSource ? (
                <div className="text-xs text-gray-500">
                    読み取り元の図面がありません（手入力・DXF取込、または図面を保管せずに取り込んだ部材）。
                </div>
            ) : (
                <>
                    <div className="text-xs text-gray-400 mb-2">{member.source_page} 頁から読み取り</div>

                    {/* 読み取り箇所のプレビュー（bbox 周辺だけを拡大表示） */}
                    {imageUrl && bbox && (() => {
                        // 枠が小さいほど強く寄る。1/枠幅 が等倍相当で、周囲の文脈を残すため 2.5 で割る
                        const zoomPct = (1 / Math.max(bbox[2] - bbox[0], 0.08) / 2.5) * 100;
                        return (
                            <div
                                className="w-full h-24 mb-2 rounded border border-zinc-700 bg-zinc-950 bg-no-repeat"
                                style={{
                                    backgroundImage: `url(${imageUrl})`,
                                    backgroundSize: `${zoomPct.toFixed(1)}% auto`,
                                    backgroundPosition:
                                        `${(((bbox[0] + bbox[2]) / 2) * 100).toFixed(1)}% ` +
                                        `${(((bbox[1] + bbox[3]) / 2) * 100).toFixed(1)}%`,
                                }}
                                aria-label="読み取り箇所のプレビュー"
                            />
                        );
                    })()}
                    {imageUrl && !bbox && (
                        <div className="text-xs text-gray-500 mb-2">
                            図面上の位置は特定できていません（頁のみ記録）。
                        </div>
                    )}

                    {edited && (
                        <div className="text-xs text-amber-300/90 mb-2">
                            AI読取値から人が修正済み
                        </div>
                    )}

                    <button
                        onClick={() => setModalOpen(true)}
                        className="w-full px-2 py-1.5 text-xs bg-blue-900/50 hover:bg-blue-800 text-blue-100 rounded"
                        title="図面と読み取り値を並べて確認する"
                    >
                        🔍 図面と照合
                    </button>
                </>
            )}

            {isModalOpen && (
                <DrawingTraceModal member={member} onClose={() => setModalOpen(false)} />
            )}
        </div>
    );
};
