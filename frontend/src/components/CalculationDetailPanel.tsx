/**
 * 計算詳細パネル
 * 開口処理、鉄筋計算、計算根拠の表示
 */
'use client';

import { notifyApiError } from '@/constants/errorMessages';
import React, { useState, useEffect, useCallback, useMemo } from 'react';
import { useProjectStore } from '@/store/useProjectStore';
import { toast } from 'sonner';
import { calculationDetailApi } from '@/services/api';
import { useEscapeToClose } from '@/hooks/useEscapeToClose';

interface CalculationDetailPanelProps {
    onClose: () => void;
}

interface CalculationReason {
    id: string;
    member_id: string | null;
    calculation_type: string;
    rule_applied: string;
    output_value: number;
    reasoning: string;
    /** 種類の名前（実務の言葉・サーバーの名前の表 services/calculation_reason_labels.py・2026-11-15） */
    type_label?: string | null;
    /** 計算の入力（種類ごとに形が違う）。最下階の柱の区分の型枠は formwork_b の column_zones から読む */
    input_values?: Record<string, unknown> | null;
    created_at: string;
}

interface OpeningResult {
    member_name: string;
    openings: {
        name: string;
        area: number;
        is_deducted: boolean;
        deduction: number;
        edge_area: number;
    }[];
}

type TabId = 'reasons' | 'openings' | 'rebar';

/** 種類の名前（サーバーが返す type_label。古い応答で無い時は種類の名前のまま出す・黙って空にしない） */
export function reasonTypeLabel(reason: CalculationReason): string {
    return reason.type_label || reason.calculation_type;
}

/** 根拠の行のまとまり（同じ種類が続く行は 1 つにまとめ、件数を出して開くと中身が見える・2026-11-15） */
export interface ReasonGroup {
    key: string;
    label: string;
    rows: CalculationReason[];
    /** 最初から開いておくか（計算の誤り・開口の控除など、読まれないと困る行は閉じない・2026-11-15 レビュー） */
    open: boolean;
}

/** 件数が多く、閉じて件数だけ見せてよい種類（毎回の計算の明細）。ほかの種類（計算の誤り・開口の控除など）は開いて出す */
const ROUTINE_REASON_TYPES = new Set(['formwork', 'formwork_b', 'geometry_volume_before_openings', 'lowest_column']);

export function groupConsecutiveReasons(reasons: CalculationReason[]): ReasonGroup[] {
    const groups: ReasonGroup[] = [];
    for (const reason of reasons) {
        const last = groups[groups.length - 1];
        if (last && last.rows[0].calculation_type === reason.calculation_type) {
            last.rows.push(reason);
        } else {
            groups.push({ key: reason.id, label: reasonTypeLabel(reason), rows: [reason],
                open: !ROUTINE_REASON_TYPES.has(reason.calculation_type) });
        }
    }
    return groups;
}

/** 区分の名前（formwork_b の column_zones の鍵 → 基準の区分の名前） */
const ZONE_LABELS: Record<string, string> = {
    lowest_column_extension: '最下階の柱の延びた分',
    foundation_column: '基礎柱',
};

/** 柱の id → その柱の formwork_b の根拠（読み込んだ根拠の中の新しい物）。行ごとに全部を探し直さない */
export function formworkByMember(reasons: CalculationReason[]): Map<string, CalculationReason> {
    const map = new Map<string, CalculationReason>();
    for (const reason of reasons) {
        if (reason.calculation_type === 'formwork_b' && reason.member_id && !map.has(reason.member_id)) {
            map.set(reason.member_id, reason);
        }
    }
    return map;
}

/** 打ち切りで形の計算の行を読めていない時の文（区分の型枠が黙って消えないように・2026-11-14 レビュー） */
export const ZONES_NOT_LOADED = '区分ごとの型枠は、同じ柱の形の計算の根拠がこの一覧に入っていないので出していません（新しい根拠だけを表示しています）';

/**
 * 最下階の柱の決めの行に添える、区分ごとの型枠（2026-11-14 壁打ち: 根拠を区分ごとの行と量で）。区分の型枠は形の計算の
 * 後に決まるので、同じ柱の formwork_b の根拠（column_zones・控除の後の柱の側面）から読む。
 * 形の計算の行が読み込んだ一覧に無い時は、打ち切りなら ZONES_NOT_LOADED、全部読んでいれば null（区分が無い）
 */
export function zoneFormworkLine(reason: CalculationReason, formwork: Map<string, CalculationReason>,
                                 truncated = false): string | null {
    if (reason.calculation_type !== 'lowest_column' || !reason.member_id) return null;
    const row = formwork.get(reason.member_id);
    if (!row) return truncated ? ZONES_NOT_LOADED : null;
    const zones = row.input_values?.column_zones as Record<string, { area_m2?: number }> | undefined;
    if (!zones) return null;
    const parts = Object.entries(ZONE_LABELS)
        .filter(([key]) => typeof zones[key]?.area_m2 === 'number')
        .map(([key, label]) => `${label} ${(zones[key].area_m2 as number).toFixed(2)}㎡`);
    return parts.length > 0 ? `型枠（柱の側面・控除の後・形の計算）: ${parts.join('・')}` : null;
}

export const CalculationDetailPanel: React.FC<CalculationDetailPanelProps> = ({ onClose }) => {
    // Esc で閉じる（2026-08-11 UX検査: 11モーダル中1つしか対応していなかった）
    useEscapeToClose(onClose);

    const { currentProject } = useProjectStore();
    const projectId = currentProject?.id;

    const [activeTab, setActiveTab] = useState<TabId>('reasons');
    const [loading, setLoading] = useState(false);
    const [reasons, setReasons] = useState<CalculationReason[]>([]);
    // 「表示できているのは全部ではない」を隠さないための件数（2026-08-01 是正）。
    // 旧実装は最新100件だけを黙って表示しており、
    // 「開口を数量に反映していない」等の注意書きが読まれないまま消えていた
    const [reasonTotal, setReasonTotal] = useState(0);
    const [reasonTruncated, setReasonTruncated] = useState(false);
    const [openingResults, setOpeningResults] = useState<OpeningResult[]>([]);
    const formworkRows = useMemo(() => formworkByMember(reasons), [reasons]);
    const reasonGroups = useMemo(() => groupConsecutiveReasons(reasons), [reasons]);

    // 計算根拠を取得
    const fetchReasons = useCallback(async () => {
        if (!projectId) return;
        setLoading(true);
        try {
            const data = await calculationDetailApi.reasons<{
                reasons?: CalculationReason[]; total?: number; truncated?: boolean;
            }>(projectId);
            setReasons(data.reasons || []);
            setReasonTotal(data.total ?? (data.reasons?.length ?? 0));
            setReasonTruncated(data.truncated === true);
        } catch (err) {
            notifyApiError(err, { fallback: '計算根拠を取得できませんでした' });
        } finally {
            setLoading(false);
        }
    }, [projectId]);

    // 開口処理を実行
    const handleProcessOpenings = async () => {
        if (!projectId) return;
        setLoading(true);
        try {
            const data = await calculationDetailApi.processOpenings<{
                members_with_openings?: OpeningResult[];
                total_deduction: number;
            }>(projectId);
            setOpeningResults(data.members_with_openings || []);
            toast.success(`開口処理完了: 控除${data.total_deduction}m²`);
            fetchReasons(); // 計算根拠も更新
        } catch (err) {
            notifyApiError(err, { fallback: '開口処理に失敗しました' });
            console.error(err);
        } finally {
            setLoading(false);
        }
    };

    useEffect(() => {
        if (activeTab === 'reasons') {
            fetchReasons();
        }
    }, [activeTab, projectId, fetchReasons]);

    const tabs = [
        { id: 'reasons', name: '計算根拠', icon: '📜' },
        { id: 'openings', name: '開口処理', icon: '🚪' },
        { id: 'rebar', name: '鉄筋計算', icon: '🔩' },
    ];

    return (
        <div className="absolute top-16 right-4 w-[450px] bg-gray-900 border border-gray-700 shadow-xl rounded-lg p-4 text-white z-50 max-h-[80vh] overflow-hidden flex flex-col">
            {/* ヘッダー */}
            <div className="flex justify-between items-center mb-4">
                <h2 className="text-xl font-bold text-purple-400">📊 計算詳細</h2>
                <button onClick={onClose} className="text-gray-400 hover:text-white text-xl">✕</button>
            </div>

            {/* タブ */}
            <div className="flex gap-1 mb-4 bg-gray-800 p-1 rounded-lg">
                {tabs.map((tab) => (
                    <button
                        key={tab.id}
                        onClick={() => setActiveTab(tab.id as TabId)}
                        className={`flex-1 py-2 px-3 rounded text-sm font-medium transition-all ${activeTab === tab.id
                            ? 'bg-purple-600 text-white'
                            : 'text-gray-400 hover:text-white hover:bg-gray-700'
                            }`}
                    >
                        {tab.icon} {tab.name}
                    </button>
                ))}
            </div>

            {/* コンテンツ */}
            <div className="flex-1 overflow-y-auto">
                {/* 計算根拠タブ */}
                {activeTab === 'reasons' && (
                    <div className="space-y-3">
                        <div className="p-3 bg-blue-900/30 border border-blue-500 rounded text-sm text-blue-200">
                            全ての計算ステップを記録しています。監査時に「なぜこの数字になったか」を説明できます。
                        </div>
                        {/* 表示件数が全件より少ないことを黙らない。
                            「ここに出ていない＝そんな根拠は無い」と誤読されると
                            注意書き（開口を反映していない等）を見落とす */}
                        {reasonTruncated && (
                            <div className="p-2 bg-amber-900/30 border border-amber-600 rounded text-xs text-amber-200">
                                ⚠ 全 {reasonTotal} 件のうち新しい {reasons.length} 件だけを表示しています。
                                古い根拠はこの一覧に出ていません。
                            </div>
                        )}
                        {loading ? (
                            <div className="text-center text-gray-400 py-8">読み込み中...</div>
                        ) : reasons.length === 0 ? (
                            <div className="text-center text-gray-400 py-8">
                                計算根拠がありません。<br />
                                積算を実行してください。
                            </div>
                        ) : (
                            reasonGroups.map((group) => {
                                const cards = group.rows.map((reason) => {
                                const zones = zoneFormworkLine(reason, formworkRows, reasonTruncated);
                                return (
                                <div key={reason.id} className="p-3 bg-gray-800 rounded border border-gray-600"
                                    data-testid="calculation-reason">
                                    <div className="flex justify-between items-start mb-2">
                                        <span className={`px-2 py-0.5 rounded text-xs font-bold ${reason.calculation_type === 'formwork' ? 'bg-teal-600' :
                                            reason.calculation_type === 'opening_deduction' ? 'bg-amber-600' :
                                                'bg-purple-600'
                                            }`}>
                                            {reasonTypeLabel(reason)}
                                        </span>
                                        <span className="text-xs text-gray-400">
                                            {new Date(reason.created_at).toLocaleString('ja-JP')}
                                        </span>
                                    </div>
                                    {/* 根拠の文は行に分かれることがある（最下階の柱の決め: 理由・最下階の柱・基礎柱の行） */}
                                    <div className="text-sm text-gray-300 mb-1 whitespace-pre-line" data-testid="calculation-reason-text">
                                        {reason.reasoning}
                                    </div>
                                    {zones && (
                                        <div className="text-sm text-gray-300 mb-1" data-testid="calculation-reason-zones">
                                            {zones}
                                        </div>
                                    )}
                                    <div className="text-xs text-gray-500">
                                        適用ルール: {reason.rule_applied}
                                    </div>
                                </div>
                                );
                                });
                                // 同じ種類が続く行は 1 つにまとめる（件数を出し、開くと中身が見える）。1 行だけならそのまま
                                if (cards.length === 1) return cards[0];
                                return (
                                    <details key={group.key} className="rounded border border-gray-700 bg-gray-900/40"
                                        open={group.open} data-testid="calculation-reason-group">
                                        <summary className="cursor-pointer px-3 py-2 text-sm font-bold text-gray-200">
                                            {group.label} {group.rows.length} 件
                                        </summary>
                                        <div className="space-y-2 px-2 pb-2">{cards}</div>
                                    </details>
                                );
                            })
                        )}
                    </div>
                )}

                {/* 開口処理タブ */}
                {activeTab === 'openings' && (
                    <div className="space-y-4">
                        <div className="p-3 bg-amber-900/30 border border-amber-500 rounded">
                            <div className="font-bold text-amber-300 mb-2">0.5㎡ルール（公共建築数量積算基準）</div>
                            <div className="text-sm text-amber-200">
                                • 案件の控除下限以下: 控除しない（既定0.5m²）<br />
                                • 控除下限を超える開口: 控除する（小口は相殺）
                            </div>
                        </div>

                        <button
                            onClick={handleProcessOpenings}
                            disabled={loading}
                            className={`w-full py-3 rounded-lg font-bold transition-all ${loading
                                ? 'bg-gray-600 cursor-not-allowed'
                                : 'bg-gradient-to-r from-amber-500 to-orange-500 hover:from-amber-400 hover:to-orange-400'
                                }`}
                        >
                            {loading ? '処理中...' : '🚪 開口処理を実行'}
                        </button>

                        {openingResults.length > 0 && (
                            <div className="space-y-2">
                                {openingResults.map((member, idx) => (
                                    <div key={idx} className="p-3 bg-gray-800 rounded border border-gray-600">
                                        <div className="font-bold text-white mb-2">{member.member_name}</div>
                                        {member.openings.map((opening, oidx) => (
                                            <div key={oidx} className="flex justify-between text-sm py-1 border-t border-gray-700">
                                                <span className="text-gray-300">{opening.name}</span>
                                                <span className={opening.is_deducted ? 'text-red-400' : 'text-green-400'}>
                                                    {opening.area}m² {opening.is_deducted ? '(控除)' : '(控除なし)'}
                                                </span>
                                            </div>
                                        ))}
                                    </div>
                                ))}
                            </div>
                        )}
                    </div>
                )}

                {/* 鉄筋計算タブ */}
                {activeTab === 'rebar' && (
                    <div className="space-y-4">
                        <div className="p-3 bg-purple-900/30 border border-purple-500 rounded">
                            <div className="font-bold text-purple-300 mb-2">鉄筋計算機能</div>
                            <div className="text-sm text-purple-200">
                                • 定着長さ: L2 = 40d（コンクリート強度別）<br />
                                • 重ね継手: 定尺12m超で自動割付<br />
                                • 質量計算: JIS G 3112準拠
                            </div>
                        </div>

                        <div className="text-center text-gray-400 py-4">
                            部材を選択してから鉄筋計算を実行してください。<br />
                            <span className="text-sm">（スプレッドシートで部材を選択 → 計算ボタン）</span>
                        </div>

                        {/* 鉄筋径一覧 */}
                        <div className="p-3 bg-gray-800 rounded border border-gray-600">
                            <div className="font-bold text-white mb-2">鉄筋単位質量（JIS G 3112）</div>
                            <div className="grid grid-cols-4 gap-2 text-sm">
                                {[
                                    { d: 10, w: 0.56 },
                                    { d: 13, w: 0.995 },
                                    { d: 16, w: 1.56 },
                                    { d: 19, w: 2.25 },
                                    { d: 22, w: 3.04 },
                                    { d: 25, w: 3.98 },
                                    { d: 29, w: 5.04 },
                                    { d: 32, w: 6.23 },
                                ].map((item) => (
                                    <div key={item.d} className="text-center p-2 bg-gray-700 rounded">
                                        <div className="font-bold text-purple-400">D{item.d}</div>
                                        <div className="text-gray-400 text-xs">{item.w} kg/m</div>
                                    </div>
                                ))}
                            </div>
                        </div>
                    </div>
                )}
            </div>
        </div>
    );
};
