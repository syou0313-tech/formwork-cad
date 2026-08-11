/**
 * 右サイドパネル
 * 選択部材のプロパティ編集
 */
'use client';

import { TERMS } from '@/constants/terms';
import { useShallow } from 'zustand/react/shallow';
import { useProjectStore } from '@/store/useProjectStore';
import { HYBRID_B_TYPES } from '@/constants/calculation';
import { SafetySection } from './properties/SafetySection';
import { StairSection } from './properties/StairSection';
import { SlopeSection } from './properties/SlopeSection';
import { DimensionSection } from './properties/DimensionSection';
import { PositionSection } from './properties/PositionSection';
import { ClassificationSection } from './properties/ClassificationSection';
import { OpeningEditor } from './OpeningEditor';
import { EmbeddedHardwareSection } from './properties/EmbeddedHardwareSection';
import { CoordinateDebugSection } from './properties/CoordinateDebugSection';
import { DrawingTraceSection } from './properties/DrawingTraceSection';

// 正典: backend calculation_constants.py / special_formwork_service.py と一致させる
// （DOM=土間 / EVE=庇。旧表記の逆転は 2026-06-11 監査で是正済み）
const MEMBER_TYPE_LABELS: Record<string, string> = {
    COL: '柱',
    GIR: '大梁',
    BEM: '小梁',
    WAL: '壁',
    SLB: 'スラブ',
    STR: '階段',
    FND: '基礎',
    FGB: '地中梁',
    RWL: '擁壁',
    PAR: 'パラペット',
    PIT: 'ピット',
    DOM: '土間',
    EVE: '庇',
    HRW: '手摺壁',
    // 特殊型枠7種（檀社長社内フォーマット・ここから入力できる）
    MIZ: '溝型枠',
    KMB: '釜場型枠',
    JTK: '人通孔型枠',
    YDS: '床段差型枠',
    LAS: 'ラス型枠',
    UCH: '打継止め型枠',
    SUC: 'スラブ打継型枠',
    OTH: 'その他',
};

export function PropertyPanel() {
    // UX最適化: useShallowで必要な値のみ購読
    const { currentProject, currentFloorId, selectedMemberIds, updateMember, isTableFocused } = useProjectStore(
        useShallow((s) => ({
            currentProject: s.currentProject,
            currentFloorId: s.currentFloorId,
            selectedMemberIds: s.selectedMemberIds,
            updateMember: s.updateMember,
            isTableFocused: s.isTableFocused,
        }))
    );

    // 選択中の部材を取得
    const currentFloor = currentProject?.floors.find(f => f.id === currentFloorId);
    const selectedMember = currentFloor?.members.find(m => selectedMemberIds.includes(m.id));

    if (!selectedMember) {
        // 表を画面いっぱいに広げている間は、空のプロパティ欄で幅を占めない
        // （2026-08-12 視覚検証: 全面表示でも右 282px が空欄のまま残っていた）。
        // 部材を選べば下の分岐で通常どおり表示される＝機能は失わない
        if (isTableFocused) return null;
        return (
            <aside
                className="sidebar w-64 lg:w-80 border-l flex flex-col shrink-0"
                aria-label="プロパティパネル"
                role="complementary"
            >
                <div className="p-4 border-b border-border">
                    <h3 className="font-semibold">プロパティ</h3>
                </div>
                <div className="p-4 text-gray-400 text-sm" aria-live="polite">
                    部材を選択してください
                </div>
            </aside>
        );
    }

    return (
        <aside
            className="sidebar w-64 lg:w-80 border-l flex flex-col h-full overflow-y-auto bg-card shrink-0"
            aria-label={`${selectedMember.name} のプロパティ`}
            role="complementary"
        >
            {/* ヘッダー */}
            {/* ヘッダー (Editable) */}
            <div className="p-4 border-b border-border bg-card sticky top-0 z-10">
                <div className="flex flex-col gap-3">
                    {/* Name Input */}
                    <div className="flex items-center gap-2">
                        <div className="flex-1">
                            <label className="text-[10px] text-gray-500 block mb-0.5">符号 (Name)</label>
                            <input
                                className="w-full bg-secondary border border-transparent hover:border-border focus:border-primary rounded px-2 py-1 font-semibold text-lg focus:outline-none transition-colors"
                                value={selectedMember.name}
                                onChange={(e) => updateMember(selectedMember.id, { name: e.target.value })}
                                onBlur={() => {
                                    // Optional: Trigger specific save toast or validation if needed
                                }}
                            />
                        </div>
                        {selectedMember.is_deleted && <span className="text-xs bg-red-900/50 text-red-400 px-2 py-0.5 rounded shrink-0">削除済み</span>}
                    </div>

                    {/* Type Select */}
                    <div className="flex justify-between items-end">
                        <div className="flex-1">
                            <label className="text-[10px] text-gray-500 block mb-0.5">部材種別 (Type)</label>
                            <select
                                className="w-full bg-secondary border border-transparent hover:border-border focus:border-primary rounded px-2 py-1 text-sm focus:outline-none transition-colors appearance-none cursor-pointer"
                                value={selectedMember.type}
                                onChange={(e) => updateMember(selectedMember.id, { type: e.target.value })}
                            >
                                {Object.entries(MEMBER_TYPE_LABELS).map(([key, label]) => (
                                    <option key={key} value={key}>{label} ({key})</option>
                                ))}
                            </select>
                        </div>
                        <div className="text-xs text-gray-600 font-mono mb-1 ml-2">ID: {selectedMember.id.slice(0, 8)}...</div>
                    </div>
                </div>
            </div>

            {/* 安全管理機能 (New Department) */}
            <SafetySection member={selectedMember} />

            {/* 型枠区分 (S1-G: 檀社長社内フォーマット用) */}
            <ClassificationSection member={selectedMember} />

            {/* 階段詳細 (High Fidelity) */}
            <StairSection member={selectedMember} />

            {/* 傾斜上面の型枠（勾配3/10超・ハンチ・2026-08-12）。
                対象部材型（梁・基礎梁・スラブ）でだけ出る＝
                柱や壁に無関係な欄を並べない */}
            <SlopeSection member={selectedMember} />

            {/* 寸法・位置 (Structured Departments) */}
            <DimensionSection member={selectedMember} />
            <PositionSection member={selectedMember} />

            {/* 図面の出所（3-3 視覚トレーサビリティ）: 寸法のすぐ下に置く。
                「この寸法はどこから来たか」は寸法を見た直後に確認したい情報 */}
            <DrawingTraceSection member={selectedMember} />

            {/* 開口部エディタ。全部材型で表示する。
                スラブ開口（階段穴・設備の抜き）は計算側が対応済みなのに入力導線が無く、
                床の抜きを型枠面積から落とせなかった（2026-08-01 段階1-4 で追加）。
                当初は壁・スラブだけに出していたが、それだと
                「開口が数量に反映されない部材型です」という警告の表示先が
                その警告が出ない型にしか存在せず、誰も警告を読めなかった（同日 是正）。
                非対応型では OpeningEditor 側が「反映されない」と明示する。 */}
            <OpeningEditor memberId={selectedMember.id} memberType={selectedMember.type} />

            {/* 打込み金物手間 (S1-E: プロジェクト設定) */}
            <EmbeddedHardwareSection />

            {/* S2-6: 座標系検証 */}
            <CoordinateDebugSection member={selectedMember} />

            {/* 要確認（計算エラー等の理由表示） */}
            {selectedMember.needs_review && (
                <div className="p-4 border-b border-border bg-red-950/30">
                    <h4 className="text-xs text-red-400 uppercase tracking-wider mb-1">⚠️ 要確認</h4>
                    <div className="text-sm text-red-200">
                        {selectedMember.review_reason || '計算できない状態です。寸法・配置を確認してください。'}
                    </div>
                </div>
            )}

            {/* 積算結果（採用系統を明示。画面の数字＝合計・内訳書の数字） */}
            {(() => {
                const isLocked = !!selectedMember.is_locked;
                const useGeometry = !isLocked && HYBRID_B_TYPES.has(selectedMember.type)
                    && selectedMember.formwork_area_sfcgal !== undefined
                    && selectedMember.formwork_area_sfcgal !== null;
                const adopted = isLocked
                    ? selectedMember.formwork_area
                    : (useGeometry ? selectedMember.formwork_area_sfcgal : selectedMember.formwork_area);
                const sourceLabel = isLocked
                    ? '人間確定値（ロック中）'
                    : (useGeometry ? '幾何計算（積算基準補正済み）' : '積算式計算');
                return (
                    <div className="p-4 border-b border-border">
                        <div className="flex items-center justify-between mb-2">
                            <h4 className="text-xs text-gray-400 uppercase tracking-wider">{TERMS.adopted}</h4>
                            {selectedMember.isDirty && (
                                <span className="text-xs bg-yellow-900/50 text-yellow-400 px-2 py-0.5 rounded flex items-center gap-1">
                                    ⚠️ {TERMS.stale}
                                </span>
                            )}
                        </div>
                        {adopted !== undefined && adopted !== null ? (
                            <div className={`text-2xl font-bold ${selectedMember.isDirty ? 'text-gray-500 line-through' : 'text-green-400'}`}>
                                {adopted.toFixed(2)} <span className="text-sm font-normal">m²</span>
                            </div>
                        ) : (
                            <div className="text-gray-500 text-sm italic">未計算（積算実行を押してください）</div>
                        )}
                        <div className="text-xs text-gray-500 mt-1">採用系統: {sourceLabel}</div>
                        {/* 参考値（採用していない側の系統） */}
                        {useGeometry && selectedMember.formwork_area !== undefined && selectedMember.formwork_area !== null && (
                            <div className="text-xs text-gray-600 mt-1">
                                参考（積算式）: {selectedMember.formwork_area.toFixed(2)} m²
                            </div>
                        )}
                        {!useGeometry && !isLocked
                            && selectedMember.formwork_area_sfcgal !== undefined
                            && selectedMember.formwork_area_sfcgal !== null && (
                            <div className="text-xs text-gray-600 mt-1">
                                参考（幾何）: {selectedMember.formwork_area_sfcgal.toFixed(2)} m²
                            </div>
                        )}
                    </div>
                );
            })()}

            {/* AI確信度 (To be refactored into ConfidenceSection later) */}
            {(() => {
                const conf = selectedMember.confidence_score ?? selectedMember.confidence;
                if (conf === undefined) return null;
                return (
                <div className="p-4">
                    <h4 className="text-xs text-gray-400 mb-2">AI確信度</h4>
                    <div className={`font-semibold ${conf >= 0.9 ? 'confidence-high' :
                        conf >= 0.7 ? 'confidence-medium' : 'confidence-low'
                        }`}>
                        {(conf * 100).toFixed(0)}%
                    </div>
                    {!selectedMember.is_confirmed && !selectedMember.is_deleted && (
                        <button
                            className="mt-2 btn-primary text-sm w-full"
                            onClick={() => updateMember(selectedMember.id, { is_confirmed: true })}
                            title="AI読取結果を目視確認済みとして承認します"
                        >
                            確認済みにする
                        </button>
                    )}
                    {selectedMember.is_confirmed && (
                        <div className="mt-2 text-xs text-green-400">✓ 確認済み</div>
                    )}
                </div>
                );
            })()}
        </aside>
    );
}
