import { formatApiError } from '@/constants/errorMessages';
import { TERMS } from '@/constants/terms';
import React, { useState } from 'react';
import { CalculationResult } from '../types';
import { calculationApi, auditApi } from '../services/api';
import { reportQuantityLabel } from '@/features/calculation/reportQuantity';
import { useEscapeToClose } from '@/hooks/useEscapeToClose';

// 積算モード定義
type CalculationMode = 'standard' | 'net' | 'diff';

const MODE_LABELS: Record<CalculationMode, { label: string; description: string; color: string }> = {
    standard: { label: '標準積算', description: '実装済みの基準規則・案件設定を適用', color: 'blue' },
    net: { label: '控除下限なし（NET）', description: '形状計算・施工条件の確認が必要', color: 'emerald' },
    diff: { label: '差分分析', description: '差分分析', color: 'purple' },
};

interface CalculationProgress {
    current?: number;
    total?: number;
    percent: number;
    message?: string;
    memberName?: string;
    memberType?: string;
    elapsedSeconds?: number;
    remainingSeconds?: number | null;
}

// 控除内訳（/api/audit/members/{id} の応答）。
// reason_status を必ず見ること: 「控除が本当に無い(computed かつ接触0件)」と
// 「まだ計算していない(not_calculated)」を同じ表示にすると、人は
// 「確認したつもり」になる。旧実装はここを混ぜていた（2026-08-03 段階3-4）
type ReasonStatus = 'computed' | 'not_calculated' | 'not_applicable';

interface AuditContact {
    other_id: string | null;
    other_name: string | null;                       // 相手部材の符号（C1-X1Y3 等）
    other_name_status: 'recorded' | 'unrecorded';    // 無名ではなく「未記録」を区別する
    other_type: string;
    /** どの面での接触か。同じ相手と複数面で接すると同じ符号が複数行並ぶため必要 */
    face_idx: number | null;
    face_label: string | null;
    /** 判定不能（SFCGAL が面積を出せなかった）のときは null。0 と区別する */
    contact_area: number | null;
    deducted: boolean;
    /** 面積が求まらず控除していない＝数量が上振れしている側。確認の必要が大きい */
    undetermined: boolean;
    judgement: string;
}

interface AuditOpening {
    id: string;
    name: string | null;
    type: string;
    width: number | null;
    height: number | null;
    area: number | null;
    area_status: string;
    over_threshold: boolean;
    threshold: number;
    /** 実際に数量へ効く控除量。壁は両面ぶん(×2)、スラブは底面1面ぶん、他は 0 */
    effective_deduction: number;
    deduction_factor: number;
    affects_quantity: boolean;
    judgement: string;
}

interface AuditData {
    member_id: string;
    member_name: string;
    member_type: string;
    floor_name: string;
    unit: string;
    adopted_area: number;
    area_source: 'geometry_b' | 'estimation_a' | 'locked';
    reason_status: ReasonStatus;
    status_label: string;
    status_detail: string | null;
    // 未計算のときは数値ではなく null が来る（0 を「控除ゼロ」と読ませないため）
    gross_faces_area: number | null;
    contact_deduction: number | null;
    small_opening_addback: number | null;
    slab_opening_deduction: number | null;
    reason_output_area: number | null;
    face_count: number | null;
    contact_threshold: number | null;
    mode: string | null;
    undetermined_contacts: number | null;
    reason_matches_adopted: boolean | null;
    contacts: AuditContact[];
    // 件数はいずれも「面接触の数」。相手部材の本数は contact_member_count
    deducted_count: number;
    not_deducted_count: number;
    undetermined_count: number;
    contact_member_count: number;
    /** 控除行の合計。接続部控除と食い違うとき（面積上限クランプ）を黙って出さない */
    contacts_sum: number | null;
    contacts_sum_matches_deduction: boolean | null;
    contacts_sum_note: string | null;
    openings: AuditOpening[];
    rule_applied: string | null;
    reasoning: string | null;
    calculated_at: string | null;
    warnings: string[];
}

const MEMBER_TYPE_LABELS: Record<string, string> = {
    COL: '柱', GIR: '大梁', BEM: '小梁', WAL: '壁', SLB: 'スラブ', SLA: 'スラブ',
    FND: '基礎', FGB: '地中梁', PAR: 'パラペット', HRW: '腰壁', DOM: '土間',
    STR: '階段', PIT: 'ピット', RWL: '擁壁', EVE: '庇',
};

const typeLabel = (t: string) => (MEMBER_TYPE_LABELS[t] ? `${MEMBER_TYPE_LABELS[t]}(${t})` : t);

const AREA_SOURCE_LABELS: Record<string, string> = {
    geometry_b: '幾何B（面接触×積算基準）',
    estimation_a: 'A式（形状特異型）',
    locked: '人が確定（ロック）',
};

const fmt = (v: number | null | undefined, digits = 2) =>
    v === null || v === undefined ? '—' : v.toFixed(digits);

/**
 * 部材1件の控除内訳。人が図面と突き合わせて検算するための画面。
 *
 * ここで絶対に混ぜてはいけない2つ:
 *   ・控除が本当に無い（根拠あり・接触0件）  → 「控除要因なし」と言い切ってよい
 *   ・まだ計算していない（根拠が無い）        → 「未計算」。控除の有無は**分かっていない**
 * 旧実装は常に空データを返し、両方を「控除要因なし」と表示していたため、
 * 実際に 6.40 m² 引かれているスラブを開いても「控除ゼロ」に見えた。
 */
const AuditPanel: React.FC<{ data: AuditData }> = ({ data }) => {
    const isComputed = data.reason_status === 'computed';
    const noDeductionFactor = isComputed && data.contacts.length === 0 && data.openings.length === 0;

    return (
        <div className="bg-black/40 rounded border border-gray-700 p-4 text-sm">
            <h5 className="font-bold text-gray-300 mb-3 border-b border-gray-700 pb-2 flex flex-wrap justify-between items-center gap-2">
                <span className="flex items-center gap-2">
                    <span>控除内訳（検算用）</span>
                    <span className="text-xs font-normal text-gray-400">
                        {data.member_name} / {typeLabel(data.member_type)} / {data.floor_name}
                    </span>
                    <span
                        className={`text-[10px] font-bold px-2 py-0.5 rounded border ${isComputed
                            ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                            : data.reason_status === 'not_calculated'
                                ? 'bg-amber-500/20 text-amber-300 border-amber-500/40'
                                : 'bg-gray-600/20 text-gray-300 border-gray-500/40'}`}
                    >
                        {data.status_label}
                    </span>
                </span>
                <span className="text-xs font-normal text-gray-500">
                    {TERMS.adoptedShort}の出どころ: {AREA_SOURCE_LABELS[data.area_source] ?? data.area_source}
                    {data.calculated_at && ` / 計算日時 ${data.calculated_at.replace('T', ' ').slice(0, 16)}`}
                </span>
            </h5>

            {/* 未計算・対象外は数字を出さない（0 を出すと「控除ゼロ」という主張になる） */}
            {!isComputed && (
                <div
                    className={`mb-3 rounded px-3 py-2 text-xs border ${data.reason_status === 'not_calculated'
                        ? 'bg-amber-500/10 border-amber-500/40 text-amber-200'
                        : 'bg-gray-700/20 border-gray-600/50 text-gray-300'}`}
                >
                    <span className="font-bold">
                        {data.reason_status === 'not_calculated' ? '⚠ 未計算' : 'ℹ 対象外'}
                    </span>
                    <span className="ml-2">{data.status_detail}</span>
                </div>
            )}

            {data.warnings.map((w, i) => (
                <div key={`warn-${i}`} className="mb-2 rounded px-3 py-2 text-xs bg-amber-500/10 border border-amber-500/40 text-amber-200">
                    ⚠ {w}
                </div>
            ))}

            {/* 計算式を1行に並べる（横1画面で読み切れる形） */}
            <div className="grid grid-cols-2 md:grid-cols-6 gap-3 mb-4">
                {[
                    { label: '面合計', value: data.gross_faces_area, tone: 'text-white' },
                    { label: '接続部控除', value: data.contact_deduction, tone: 'text-red-400', sign: '−' },
                    { label: '小開口戻し', value: data.small_opening_addback, tone: 'text-emerald-400', sign: '＋' },
                    { label: 'スラブ開口控除', value: data.slab_opening_deduction, tone: 'text-red-400', sign: '−' },
                    { label: '根拠の値', value: data.reason_output_area, tone: 'text-blue-300' },
                    { label: TERMS.adoptedShort, value: data.adopted_area, tone: 'text-blue-200 font-bold' },
                ].map((c) => (
                    <div key={c.label} className="bg-gray-800/40 rounded border border-gray-700/50 px-2 py-1.5">
                        <p className="text-gray-500 text-[10px]">{c.label}</p>
                        <p className={`font-mono ${c.tone}`}>
                            {c.value === null ? '未計算' : `${c.sign ?? ''}${fmt(c.value)}`}
                            {c.value !== null && <span className="text-gray-500 text-[10px] ml-1">m²</span>}
                        </p>
                    </div>
                ))}
            </div>

            {isComputed && (
                <p className="text-[11px] text-gray-500 mb-3">
                    面数 {data.face_count} / 接続部の控除閾値 {fmt(data.contact_threshold)} m²
                    （これ以下の接触は控除しない）/ 積算モード {data.mode}
                    {data.undetermined_contacts ? (
                        <span className="text-amber-400 ml-2">
                            判定不能 {data.undetermined_contacts} 件（控除せず計上＝多めの側）
                        </span>
                    ) : null}
                </p>
            )}

            {/* 控除要因（接触） */}
            <div className="space-y-2">
                <p className="text-xs font-semibold text-gray-400">
                    控除要因（接触した相手部材）:
                    {isComputed && (
                        <span className="text-gray-500 font-normal ml-2">
                            {/* 「件」は面ごとの接触数。1本の梁が同じ柱と3面で接すれば3件。
                                相手部材の本数と読み違えられないよう両方出す */}
                            控除 {data.deducted_count} 面 / 控除しない {data.not_deducted_count} 面
                            {data.undetermined_count > 0 && (
                                <span className="text-amber-400"> / 判定不能 {data.undetermined_count} 面</span>
                            )}
                            <span className="ml-1">（相手部材 {data.contact_member_count} 本）</span>
                        </span>
                    )}
                </p>
                {/* 控除行を人が足した値と上段の「接続部控除」が合うか。
                    合わないまま表を出すのは検算道具として最悪の壊れ方 */}
                {isComputed && data.contacts_sum !== null && (
                    <p className={`text-[11px] ${data.contacts_sum_matches_deduction === false
                        ? 'text-amber-300' : 'text-gray-500'}`}>
                        控除行の合計 {fmt(data.contacts_sum)} m²
                        {data.contacts_sum_matches_deduction === true
                            && ' ＝ 接続部控除（一致）'}
                        {data.contacts_sum_note && ` — ${data.contacts_sum_note}`}
                    </p>
                )}

                {!isComputed ? (
                    <p className="text-amber-300/80 text-xs italic">
                        まだ計算していないため、控除の有無は分かっていません（「控除なし」ではありません）
                    </p>
                ) : noDeductionFactor ? (
                    <p className="text-gray-400 text-xs italic">
                        控除要因なし（接触・開口とも 0 件。根拠を確認済み）
                    </p>
                ) : (
                    <div className="overflow-x-auto">
                        <table className="w-full text-xs">
                            <thead className="text-gray-500">
                                <tr className="border-b border-gray-700/60">
                                    <th className="text-left font-medium py-1 px-2">相手部材</th>
                                    <th className="text-left font-medium py-1 px-2">種別</th>
                                    {/* 同じ相手が複数の面で接すると同じ符号が複数行並ぶ。
                                        面が読めないと「理由なく重複した行」に見える */}
                                    <th className="text-left font-medium py-1 px-2">面</th>
                                    <th className="text-right font-medium py-1 px-2">接触面積 (m²)</th>
                                    <th className="text-left font-medium py-1 px-2">判定</th>
                                </tr>
                            </thead>
                            <tbody>
                                {data.contacts.map((c, i) => (
                                    <tr
                                        key={`c-${i}`}
                                        className={`border-b border-gray-800/60 ${c.deducted ? 'bg-red-500/5' : ''}`}
                                    >
                                        <td className="py-1 px-2 font-medium">
                                            {c.other_name_status === 'recorded' ? (
                                                <span className="text-gray-100">{c.other_name}</span>
                                            ) : (
                                                <span className="text-amber-300/80 italic">符号が未記録（再計算で記録）</span>
                                            )}
                                        </td>
                                        <td className="py-1 px-2 text-gray-400">{typeLabel(c.other_type)}</td>
                                        <td className="py-1 px-2 text-gray-500 font-mono">
                                            {c.face_label ?? '—'}
                                        </td>
                                        <td className={`py-1 px-2 text-right font-mono ${c.undetermined
                                            ? 'text-amber-300' : c.deducted ? 'text-red-400' : 'text-gray-400'}`}>
                                            {c.undetermined
                                                ? '判定不能'
                                                : c.deducted ? `−${fmt(c.contact_area, 3)}` : fmt(c.contact_area, 3)}
                                        </td>
                                        <td className="py-1 px-2">
                                            <span className={c.undetermined
                                                ? 'text-amber-300' : c.deducted ? 'text-red-300' : 'text-gray-500'}>
                                                {c.judgement}
                                            </span>
                                        </td>
                                    </tr>
                                ))}
                                {data.openings.map((o, i) => (
                                    <tr key={`o-${i}`} className="border-b border-gray-800/60 bg-yellow-500/5">
                                        <td className="py-1 px-2 text-yellow-200">
                                            開口 {o.name ?? o.type}
                                            {o.width !== null && o.height !== null && (
                                                <span className="text-gray-500 ml-1">
                                                    {o.width}×{o.height} m
                                                </span>
                                            )}
                                        </td>
                                        <td className="py-1 px-2 text-gray-400">開口</td>
                                        <td className="py-1 px-2 text-gray-500">—</td>
                                        {/* 実効の控除量を出す。壁の開口は両面ぶん効くので、
                                            開口面積をそのまま出すと上段の集計セルと2倍ずれる */}
                                        <td className="py-1 px-2 text-right font-mono text-yellow-300">
                                            {o.area === null ? '—' : fmt(o.area, 3)}
                                            {o.affects_quantity && o.effective_deduction > 0 && (
                                                <span className="text-red-400 ml-1">
                                                    （実効 −{fmt(o.effective_deduction, 3)}）
                                                </span>
                                            )}
                                        </td>
                                        <td className={`py-1 px-2 ${o.affects_quantity ? 'text-gray-400' : 'text-gray-500'}`}>
                                            {o.judgement}
                                        </td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                )}
            </div>

            {data.reasoning && (
                <p className="mt-3 text-[11px] text-gray-500 leading-relaxed">
                    <span className="text-gray-400">根拠文: </span>{data.reasoning}
                </p>
            )}
            {data.rule_applied && (
                <p className="mt-1 text-[11px] text-gray-600">適用ルール: {data.rule_applied}</p>
            )}
        </div>
    );
};

interface CalculationModalProps {
    isOpen: boolean;
    onClose: () => void;
    result: CalculationResult | null;
    isLoading: boolean;
    progress?: CalculationProgress | null;  // SSE進捗用
    currentMode?: CalculationMode;
    onModeChange?: (mode: CalculationMode) => void;
}

export const CalculationModal: React.FC<CalculationModalProps> = ({
    isOpen,
    onClose,
    result,
    isLoading,
    progress,
    currentMode = 'standard',
    onModeChange,
}) => {
    // Esc で閉じる（2026-08-11 UX検査）。開いている時だけ有効
    useEscapeToClose(onClose, isOpen);
    const [activeTab, setActiveTab] = useState<'dashboard' | 'details'>('dashboard');
    const [expandedAuditId, setExpandedAuditId] = useState<string | null>(null);
    const [auditData, setAuditData] = useState<AuditData | null>(null);
    const [isLoadingAudit, setIsLoadingAudit] = useState(false);
    const [auditError, setAuditError] = useState<string | null>(null);
    const [lastAuditMemberId, setLastAuditMemberId] = useState<string | null>(null);

    const handleAuditClick = async (memberId: string) => {
        if (expandedAuditId === memberId) {
            setExpandedAuditId(null);
            setAuditData(null);
            setAuditError(null);
            return;
        }

        setIsLoadingAudit(true);
        setExpandedAuditId(memberId);
        setLastAuditMemberId(memberId);
        setAuditError(null);
        try {
            const data = await auditApi.getMemberAudit(memberId);
            setAuditData(data);
        } catch (error) {
            console.error('Audit failed:', error);
            setAuditError(formatApiError(error, 'Audit情報の取得に失敗しました'));
            setExpandedAuditId(null);
        } finally {
            setIsLoadingAudit(false);
        }
    };

    const handleRetryAudit = () => {
        if (lastAuditMemberId) {
            setAuditError(null);
            handleAuditClick(lastAuditMemberId);
        }
    };

    const drawingCoverage = result?.completion?.drawing_coverage;
    const memberReviewIncomplete = (result?.completion?.excluded_count ?? 0) > 0
        || (result?.completion?.unconfirmed_count ?? 0) > 0;

    if (!isOpen) return null;

    const handleExport = (format: 'csv' | 'excel' | 'pdf') => {
        if (!result) return;
        const url = calculationApi.getExportUrl(result.project_id, format);
        window.location.href = url;
    };

    // 計算根拠報告書（元請へ出す根拠書）。上の 'pdf' は積算結果レポートという
    // 別文書で、部材別の採用値・その根拠・出所別内訳・承認情報を含まない。
    // 画面からこの経路が無いと、単一系統に揃えた根拠書を誰も出力できない
    const handleExportAuditReport = () => {
        if (!result) return;
        window.location.href = calculationApi.getAuditReportUrl(result.project_id);
    };

    return (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-md p-4 transition-all duration-300">
            <div
                role="dialog"
                aria-modal="true"
                aria-labelledby="calculation-modal-title"
                className="bg-gray-900 border border-gray-700 rounded-xl shadow-2xl w-full max-w-5xl h-[85vh] flex flex-col overflow-hidden animate-in fade-in zoom-in-95 duration-200"
            >
                {/* Header */}
                <div className="flex-none p-5 border-b border-gray-800 bg-gray-900/50 flex justify-between items-center">
                    <div className="flex items-center gap-3">
                        <div className="p-2 bg-blue-500/10 rounded-lg text-blue-400">
                            <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><rect width="18" height="18" x="3" y="4" rx="2" ry="2" /><line x1="16" x2="16" y1="2" y2="6" /><line x1="8" x2="8" y1="2" y2="6" /><line x1="3" x2="21" y1="10" y2="10" /><path d="m9 16 2 2 4-4" /></svg>
                        </div>
                        <div>
                            <h2 id="calculation-modal-title" className="text-xl font-bold text-white tracking-tight">積算結果レポート</h2>
                            <div className="flex items-center gap-2 mt-0.5">
                                <span className="bg-blue-500/20 text-blue-300 text-[10px] font-bold px-2 py-0.5 rounded border border-blue-500/30 uppercase tracking-widest">
                                    数量と計算根拠
                                </span>
                                <span className="text-xs text-gray-500 font-medium">部材・階ごとの結果</span>
                            </div>
                        </div>
                    </div>
                    <div className="flex items-center gap-4">
                        {/* エクスポートボタン */}
                        {result && (
                            <div className="flex items-center gap-1">
                                <a
                                    href={`/api/projects/${result.project_id}/export/csv`}
                                    download
                                    className="bg-green-700 hover:bg-green-600 text-white text-xs px-3 py-1.5 rounded flex items-center gap-1 transition-colors"
                                    title="CSVエクスポート"
                                >
                                    📄 CSV
                                </a>
                                <a
                                    href={`/api/projects/${result.project_id}/export/excel`}
                                    download
                                    className="bg-blue-700 hover:bg-blue-600 text-white text-xs px-3 py-1.5 rounded flex items-center gap-1 transition-colors"
                                    title="Excelエクスポート"
                                >
                                    📊 Excel
                                </a>
                            </div>
                        )}
                        {/* モード選択ドロップダウン */}
                        {onModeChange && (
                            <div className="flex items-center gap-2">
                                <span className="text-xs text-gray-500">Mode:</span>
                                <select
                                    value={currentMode}
                                    disabled={isLoading}
                                    onChange={(e) => onModeChange(e.target.value as CalculationMode)}
                                    title="計算モードを選択"
                                    className="bg-gray-800 border border-gray-700 text-white text-sm rounded-lg px-3 py-1.5 focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                                >
                                    {Object.entries(MODE_LABELS).map(([mode, { label }]) => (
                                        <option key={mode} value={mode}>
                                            {label}
                                        </option>
                                    ))}
                                </select>
                                {/* Mode Description Tooltip */}
                                <div className="group relative ml-1">
                                    <span className="text-gray-500 cursor-help">ⓘ</span>
                                    <div className="absolute right-0 top-full mt-2 w-64 bg-gray-900 border border-gray-700 p-3 rounded shadow-xl text-xs z-50 invisible group-hover:visible transition-all">
                                        <div className="font-bold text-white mb-1">{MODE_LABELS[currentMode].label}</div>
                                        <div className="text-gray-300 mb-2">{MODE_LABELS[currentMode].description}</div>
                                        {currentMode === 'standard' && <div className="text-blue-400">標準では、案件の控除下限以下の開口は控除しません（既定0.5㎡）。</div>}
                                        {currentMode === 'net' && <div className="text-emerald-400">開口・接続部の控除下限を適用しない計算です。部材ごとの面方向条件は残ります。開口見込の全面積や実施工の型枠面積を表すものではありません。施工条件と照合して採用してください。</div>}
                                        {currentMode === 'diff' && <div className="text-purple-400">※標準と実質の差分を表示します。</div>}
                                    </div>
                                </div>
                            </div>
                        )}
                        <button
                            onClick={onClose}
                            className="text-gray-400 hover:text-white hover:bg-white/10 w-8 h-8 flex items-center justify-center rounded-full transition-all"
                        >
                            ✕
                        </button>
                    </div>
                </div>

                {/* Body */}
                <div className="flex-1 flex flex-col min-h-0">
                    {isLoading ? (
                        <div className="flex-1 flex flex-col justify-center items-center gap-6 px-8">
                            {/* ローディングスピナー */}
                            <div className="relative">
                                <div className="animate-spin rounded-full h-12 w-12 border-t-2 border-b-2 border-blue-500"></div>
                                <div className="absolute inset-0 flex items-center justify-center">
                                    <div className="h-2 w-2 bg-blue-500 rounded-full animate-pulse"></div>
                                </div>
                            </div>

                            {/* プログレスバー */}
                            {progress ? (
                                <div className="w-full max-w-md space-y-3">
                                    {/* メインプログレスバー */}
                                    <div role="progressbar" aria-label="積算の進み具合" aria-valuenow={progress.percent}
                                        className="w-full bg-gray-800 rounded-full h-3 overflow-hidden">
                                        <div
                                            className="h-full bg-gradient-to-r from-blue-500 to-blue-400 rounded-full transition-all duration-300 ease-out"
                                            style={{ width: `${progress.percent}%` }}
                                        ></div>
                                    </div>

                                    {/* 進捗詳細 */}
                                    <div className="flex justify-between items-center text-sm">
                                        <span className="text-blue-400 font-bold">{progress.percent}%</span>
                                        {progress.current != null && progress.total != null && <span className="text-gray-500">
                                            {progress.current} / {progress.total} 部材
                                        </span>}
                                    </div>

                                    {progress.message && <p className="text-center text-gray-400 text-sm">{progress.message}</p>}

                                    {/* 現在処理中の部材 */}
                                    {progress.memberName && (
                                        <div className="text-center text-gray-400 text-sm">
                                            <span className="text-gray-500">処理中: </span>
                                            <span className="text-white font-medium">{progress.memberName}</span>
                                            {progress.memberType && (
                                                <span className="ml-2 px-2 py-0.5 rounded text-xs bg-gray-700 text-gray-300">
                                                    {progress.memberType}
                                                </span>
                                            )}
                                        </div>
                                    )}

                                    {/* 残り時間表示 */}
                                    {progress.remainingSeconds !== undefined && progress.remainingSeconds !== null && (
                                        <div className="text-center text-gray-500 text-xs mt-2">
                                            ⏳ 残り約 {progress.remainingSeconds} 秒
                                        </div>
                                    )}
                                </div>
                            ) : (
                                <span className="text-blue-400 font-medium animate-pulse">
                                    PostGISによる厳密幾何演算を実行中...
                                </span>
                            )}
                        </div>
                    ) : result ? (
                        <>
                            {/* Tabs */}
                            <div className="flex px-6 border-b border-gray-800 bg-gray-900/30">
                                <button
                                    onClick={() => setActiveTab('dashboard')}
                                    className={`px-4 py-3 text-sm font-medium border-b-2 transition-colors flex items-center gap-2 ${activeTab === 'dashboard' ? 'border-blue-500 text-blue-400' : 'border-transparent text-gray-400 hover:text-gray-200'}`}
                                >
                                    <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><rect width="7" height="9" x="3" y="3" rx="1" /><rect width="7" height="5" x="14" y="3" rx="1" /><rect width="7" height="9" x="14" y="12" rx="1" /><rect width="7" height="5" x="3" y="16" rx="1" /></svg>
                                    ダッシュボード
                                </button>
                                <button
                                    onClick={() => setActiveTab('details')}
                                    className={`px-4 py-3 text-sm font-medium border-b-2 transition-colors flex items-center gap-2 ${activeTab === 'details' ? 'border-blue-500 text-blue-400' : 'border-transparent text-gray-400 hover:text-gray-200'}`}
                                >
                                    <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><line x1="8" x2="21" y1="6" y2="6" /><line x1="8" x2="21" y1="12" y2="12" /><line x1="8" x2="21" y1="18" y2="18" /><line x1="3" x2="3.01" y1="6" y2="6" /><line x1="3" x2="3.01" y1="12" y2="12" /><line x1="3" x2="3.01" y1="18" y2="18" /></svg>
                                    詳細データ
                                </button>
                            </div>

                            {/* Content */}
                            <div className="flex-1 overflow-auto p-6 scrollbar-thin scrollbar-thumb-gray-700 scrollbar-track-transparent">
                                {result.modeComparison && (
                                    <section aria-label="型枠面積の差分分析" className="mb-5 space-y-1 rounded border border-purple-700/50 bg-gray-800 p-4 text-sm text-gray-200">
                                        <h3 className="font-semibold">型枠面積の差分分析</h3>
                                        <p>標準 {result.total_formwork_area.toFixed(2)} m² − 実質 {result.modeComparison.netArea.toFixed(2)} m² ＝ 差分 {result.modeComparison.difference.toFixed(2)} m²</p>
                                        <p className="text-gray-400">以下の内訳は標準モードの数量です。</p>
                                    </section>
                                )}
                                {activeTab === 'dashboard' ? (
                                    <div className="space-y-8 animate-in slide-in-from-bottom-2 duration-300">
                                        {/* KPI Cards */}
                                        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                                            <div className="bg-gradient-to-br from-gray-800 to-gray-900 p-6 rounded-xl border border-gray-700 shadow-lg relative group overflow-hidden">
                                                <div className="absolute inset-0 bg-blue-500/5 group-hover:bg-blue-500/10 transition-colors"></div>
                                                <div className="relative z-10">
                                                    <h3 className="text-gray-400 text-xs font-semibold uppercase tracking-wider mb-1">{result.completion?.status === 'partial' ? '計算済み型枠面積 小計（未完了）' : '型枠総面積'}</h3>
                                                    <div className="flex items-baseline gap-3">
                                                        <span className="text-4xl font-bold text-white tracking-tight">{result.total_formwork_area.toFixed(2)}</span>
                                                        <span className="text-gray-500 font-medium">m²</span>
                                                    </div>
                                                    {result.completion?.status === 'partial' && <div role="status" aria-label="積算の未完了理由" className="mt-2 space-y-2 text-xs text-amber-300">
                                                        <p>計算済み {result.completion.calculated_count}件 / 未計算 {result.completion.excluded_count}件 / 入力未確認 {result.completion.unconfirmed_count}件</p>
                                                        {memberReviewIncomplete && <p>未計算や入力未確認の部材があります。部材の原図照合と必要な入力修正・再計算を行ってください。</p>}
                                                        {drawingCoverage?.status === 'partial' && <>
                                                            <p>図面未確認 {drawingCoverage.pending_page_count}頁 / 確認不能 {drawingCoverage.failed_page_count}頁（全{drawingCoverage.total_page_count}頁）</p>
                                                            {drawingCoverage.issues.length > 0 && <ul className="list-disc pl-4">
                                                                {drawingCoverage.issues.map((issue, index) => <li key={index}>{issue}</li>)}
                                                            </ul>}
                                                            <p>「図面全体の照合」で各頁の状態と根拠を記録し、全体確認を完了してください。</p>
                                                        </>}
                                                    </div>}
                                                    {result.diff && (
                                                        <div className={`mt-3 text-sm font-medium flex items-center gap-1 ${result.diff.formwork_area > 0 ? "text-red-400" : result.diff.formwork_area < 0 ? "text-emerald-400" : "text-gray-500"}`}>
                                                            {result.diff.formwork_area !== 0 && (
                                                                <span>{result.diff.formwork_area > 0 ? "▲" : "▼"} 前回比: {result.diff.formwork_area > 0 ? "+" : ""}{result.diff.formwork_area.toFixed(2)} m²</span>
                                                            )}
                                                            {result.diff.formwork_area === 0 && <span>前回と同じ</span>}
                                                        </div>
                                                    )}
                                                </div>
                                                <div className="absolute top-4 right-4 text-blue-500/20 group-hover:text-blue-500/30 transition-colors">
                                                    <svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"><path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z" /><path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z" /></svg>
                                                </div>
                                            </div>

                                            <div className="bg-gradient-to-br from-gray-800 to-gray-900 p-6 rounded-xl border border-gray-700 shadow-lg relative group overflow-hidden">
                                                <div className="absolute inset-0 bg-emerald-500/5 group-hover:bg-emerald-500/10 transition-colors"></div>
                                                <div className="relative z-10">
                                                    <h3 className="text-gray-400 text-xs font-semibold uppercase tracking-wider mb-1">{result.completion?.status === 'partial' ? '計算済みコンクリート体積 小計（未完了）' : 'コンクリート総体積'}</h3>
                                                    <div className="flex items-baseline gap-3">
                                                        <span className="text-4xl font-bold text-white tracking-tight">{result.total_concrete_volume.toFixed(2)}</span>
                                                        <span className="text-gray-500 font-medium">m³</span>
                                                    </div>
                                                    {result.diff && (
                                                        <div className={`mt-3 text-sm font-medium flex items-center gap-1 ${result.diff.concrete_volume > 0 ? "text-red-400" : result.diff.concrete_volume < 0 ? "text-emerald-400" : "text-gray-500"}`}>
                                                            {result.diff.concrete_volume !== 0 && (
                                                                <span>{result.diff.concrete_volume > 0 ? "▲" : "▼"} 前回比: {result.diff.concrete_volume > 0 ? "+" : ""}{result.diff.concrete_volume.toFixed(2)} m³</span>
                                                            )}
                                                            {result.diff.concrete_volume === 0 && <span>前回と同じ</span>}
                                                        </div>
                                                    )}
                                                </div>
                                                <div className="absolute top-4 right-4 text-emerald-500/20 group-hover:text-emerald-500/30 transition-colors">
                                                    <svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z" /><polyline points="3.27 6.96 12 12.01 20.73 6.96" /><line x1="12" y1="22.08" x2="12" y2="12" /></svg>
                                                </div>
                                            </div>
                                        </div>

                                        {/* Breakdown Grid */}
                                        <div className="grid grid-cols-1 lg:grid-cols-2 gap-8">
                                            {/* By Type */}
                                            <div>
                                                <h4 className="text-sm font-semibold text-gray-400 mb-4 flex items-center gap-2">
                                                    <span className="w-2 h-2 rounded-full bg-blue-500"></span>
                                                    部材別内訳
                                                </h4>
                                                <div className="space-y-3">
                                                    {Object.entries(result.by_type).map(([type, data]) => (
                                                        <div key={type} className="bg-gray-800/40 rounded-lg p-3 border border-gray-700/50 flex flex-col gap-2">
                                                            <div className="flex justify-between items-center">
                                                                <span className="font-bold text-gray-200">{type}</span>
                                                                <span className="text-xs text-gray-500">{data.formwork.toFixed(2)} m²</span>
                                                            </div>
                                                            {/* Simple Bar Chart */}
                                                            <div className="h-1.5 w-full bg-gray-700 rounded-full overflow-hidden">
                                                                <div
                                                                    className="h-full bg-blue-500 rounded-full"
                                                                    style={{ width: `${(data.formwork / result.total_formwork_area) * 100}%` }}
                                                                ></div>
                                                            </div>
                                                        </div>
                                                    ))}
                                                </div>
                                            </div>

                                            {/* By Floor */}
                                            <div>
                                                <h4 className="text-sm font-semibold text-gray-400 mb-4 flex items-center gap-2">
                                                    <span className="w-2 h-2 rounded-full bg-purple-500"></span>
                                                    階別内訳
                                                </h4>
                                                <div className="bg-gray-800/40 rounded-lg border border-gray-700/50 overflow-hidden">
                                                    <table className="w-full text-sm">
                                                        <thead className="bg-gray-800 text-gray-400 text-xs uppercase">
                                                            <tr>
                                                                <th className="px-4 py-2 text-left font-medium">Floor</th>
                                                                <th className="px-4 py-2 text-right font-medium">Area (m²)</th>
                                                                <th className="px-4 py-2 text-right font-medium">Vol (m³)</th>
                                                            </tr>
                                                        </thead>
                                                        <tbody className="divide-y divide-gray-700/50">
                                                            {Object.entries(result.by_floor).map(([floor, data]) => (
                                                                <tr key={floor} className="hover:bg-gray-700/30 transition-colors">
                                                                    <td className="px-4 py-2 font-medium text-gray-300">{floor}</td>
                                                                    <td className="px-4 py-2 text-right text-blue-300 font-mono">{data.formwork.toFixed(2)}</td>
                                                                    <td className="px-4 py-2 text-right text-green-300 font-mono">{data.concrete.toFixed(2)}</td>
                                                                </tr>
                                                            ))}
                                                        </tbody>
                                                    </table>
                                                </div>
                                            </div>
                                        </div>
                                    </div>
                                ) : (
                                    <div className="h-full animate-in slide-in-from-right-2 duration-300">
                                        {/* Details Table */}
                                        <div className="border border-gray-700 rounded-lg overflow-hidden bg-gray-800/20">
                                            <table className="w-full text-sm text-left text-gray-300">
                                                <thead className="text-xs text-gray-400 uppercase bg-gray-800 sticky top-0">
                                                    <tr>
                                                        <th className="px-4 py-3 font-medium">Name</th>
                                                        <th className="px-4 py-3 font-medium">Type</th>
                                                        <th className="px-4 py-3 font-medium">Floor</th>
                                                        <th className="px-4 py-3 font-medium text-right">Formwork (m²)</th>
                                                        <th className="px-4 py-3 font-medium text-right">Concrete (m³)</th>
                                                        <th className="px-4 py-3 font-medium text-center">Action</th>
                                                    </tr>
                                                </thead>
                                                <tbody className="divide-y divide-gray-700/50">
                                                    {result.details.map((item, index) => (
                                                        <React.Fragment key={index}>
                                                            <tr className={`hover:bg-gray-700/30 transition-colors ${expandedAuditId === item.id ? 'bg-gray-800' : ''}`}>
                                                                <td className="px-4 py-2.5 font-medium text-white">{item.name}</td>
                                                                <td className="px-4 py-2.5">
                                                                    <span className="px-2 py-0.5 rounded text-xs bg-gray-700 text-gray-300">{item.type}</span>
                                                                </td>
                                                                <td className="px-4 py-2.5">{item.floor_name}</td>
                                                                <td className="px-4 py-2.5 text-right font-mono text-blue-300">{reportQuantityLabel(item, item.formwork_area, 2)}</td>
                                                                <td className="px-4 py-2.5 text-right font-mono text-green-300">{reportQuantityLabel(item, item.concrete_volume, 2)}</td>
                                                                <td className="px-4 py-2.5 text-center">
                                                                    <button
                                                                        onClick={() => handleAuditClick(item.id)}
                                                                        disabled={isLoadingAudit}
                                                                        aria-label={`部材 ${item.name} の監査情報を表示`}
                                                                        className="text-xs px-2 py-1 bg-gray-700 hover:bg-gray-600 text-gray-300 rounded border border-gray-600 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                                                                    >
                                                                        {isLoadingAudit && expandedAuditId === item.id ? 'Loading...' : 'Audit'}
                                                                    </button>
                                                                </td>
                                                            </tr>
                                                            {auditError && lastAuditMemberId === item.id && (
                                                                <tr className="bg-gray-900/50">
                                                                    <td colSpan={6} className="px-4 py-2">
                                                                        <div className="text-sm text-red-400 bg-red-500/10 rounded p-2 flex items-center justify-between border border-red-500/20">
                                                                            <span>{auditError}</span>
                                                                            <button
                                                                                onClick={handleRetryAudit}
                                                                                className="text-xs underline ml-2 hover:text-red-300"
                                                                            >
                                                                                再試行
                                                                            </button>
                                                                        </div>
                                                                    </td>
                                                                </tr>
                                                            )}
                                                            {/* member_id も突き合わせる。連打で前の部材の応答が
                                                                後から届いても、別部材の内訳を出さない */}
                                                            {expandedAuditId === item.id && auditData
                                                                && auditData.member_id === item.id && (
                                                                <tr className="bg-gray-900/50">
                                                                    <td colSpan={6} className="p-4">
                                                                        <AuditPanel data={auditData} />
                                                                    </td>
                                                                </tr>
                                                            )}
                                                        </React.Fragment>
                                                    ))}
                                                </tbody>
                                            </table>
                                        </div>
                                    </div>
                                )}
                            </div>
                        </>
                    ) : (
                        <div className="flex-1 flex flex-col items-center justify-center text-gray-500">
                            <span className="text-6xl mb-4 opacity-20">📊</span>
                            <p>データがありません。積算を実行してください。</p>
                        </div>
                    )}
                </div>

                {/* Footer */}
                <div className="flex-none p-4 border-t border-gray-800 bg-gray-900/50 flex justify-between items-center">
                    <p className="text-xs text-gray-600">
                        表示値は設定された計算条件による結果です。元図面・施工条件と照合してください。
                    </p>
                    <div className="flex gap-3">
                        {result && (
                            <>
                                <button
                                    onClick={() => handleExport('csv')}
                                    className="px-4 py-2 bg-gray-800 text-gray-300 hover:text-white hover:bg-gray-700 rounded-lg text-sm font-medium transition-colors flex items-center gap-2 border border-gray-700"
                                >
                                    CSV
                                </button>
                                <button
                                    onClick={() => handleExport('excel')}
                                    className="px-4 py-2 bg-emerald-600/20 text-emerald-400 hover:bg-emerald-600/30 border border-emerald-500/30 rounded-lg text-sm font-medium transition-colors flex items-center gap-2"
                                >
                                    Excel
                                </button>
                                <button
                                    onClick={() => handleExport('pdf')}
                                    title="積算結果レポートPDF（部材ごとの計算結果一覧）"
                                    className="px-4 py-2 bg-red-600/20 text-red-400 hover:bg-red-600/30 border border-red-500/30 rounded-lg text-sm font-medium transition-colors flex items-center gap-2"
                                >
                                    PDF
                                </button>
                                <button
                                    onClick={handleExportAuditReport}
                                    title="計算根拠報告書PDF（提出する数量とその根拠・出所別内訳・承認情報。元請提出用）"
                                    className="px-4 py-2 bg-red-600/30 text-red-200 hover:bg-red-600/40 border border-red-500/40 rounded-lg text-sm font-bold transition-colors flex items-center gap-2"
                                >
                                    根拠書PDF
                                </button>
                            </>
                        )}
                    </div>
                </div>
            </div>
        </div>
    );
};

