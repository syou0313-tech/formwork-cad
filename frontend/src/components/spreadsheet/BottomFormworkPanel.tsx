'use client';

import React, { useEffect, useMemo, useState } from 'react';
import { bottomFormworkApi, BottomFormworkResponse } from '@/services/api';
import { useProjectStore } from '@/store/useProjectStore';
import { formatApiError } from '@/constants/errorMessages';
import { TERMS } from '@/constants/terms';

const TYPE_LABELS: Record<string, string> = {
    COL: '柱', GIR: '大梁', BEM: '小梁', WAL: '壁', SLB: 'スラブ', SLA: 'スラブ',
    FND: '基礎', FGB: '地中梁', PAR: 'パラペット', STR: '階段', RWL: '擁壁',
    PIT: 'ピット', DOM: '土間', EVE: '庇', HRW: '手すり壁', MIZ: '溝型枠',
    KMB: '釜場型枠', JTK: '人通孔型枠', YDS: '床段差型枠', LAS: 'ラス型枠',
    UCH: '打継止め型枠', SUC: 'スラブ打継型枠',
};

const REASONS: Record<string, string> = {
    BOTTOM_FACE_EXCLUDED: '底面型枠不要の指定',
    FOUNDATION_BEAM_BOTTOM_NOT_COUNTED: '基礎梁の底面は基準により計上しません（必要な部材は指定します）',
    NO_BOTTOM_IN_FORMULA: 'この部材の積算式は下面を計上しません',
    NO_BOTTOM_IN_GEOMETRY: 'この部材は下面を計上しません',
    MANUAL_LOCK: '手動ロック中です。下面を確認するにはロックを解除して再計算してください',
    NOT_CALCULATED: '積算を実行してください',
    BOTTOM_BREAKDOWN_MISSING: '下面の計算根拠がありません。未承認の案件で再計算してください',
    INCOMPATIBLE_CALCULATION: '計算根拠が採用数量と一致しません。再計算してください',
    CALCULATION_ERROR: '計算に必要な入力を確認してください',
    UNSUPPORTED_MEMBER_TYPE: 'この特殊部材の下面は分離できていません',
    LANDING_DIMENSIONS_MISSING: '踊り場の幅・奥行を確認してください',
    DIMENSIONS_MISSING: '幅・高さ・奥行を確認してください',
    INPUT_EVIDENCE_UNRESOLVED: '原図との対応根拠が未解決（同じ階の控除影響を含む）',
    UNDETERMINED_CONTACT: '下面の接触面積を確定できませんでした',
    OPENING_CALCULATION_FAILED: '下面の開口控除を確定できませんでした',
    FULLY_CONSUMED: '上位部材に完全に含まれるため、下面は0㎡です',
    OPENING_EXCEEDS_BOTTOM: '開口が下面の残面積を超えるため、下面控除を上限処理しています',
};

const area = (value: number) => {
    // 保存・集計は未丸め。Intlの既定halfExpandで既存数量の四捨五入に合わせる。
    // 先に100倍して丸めると1.005などで浮動小数点誤差が境界判定へ混ざる。
    return value.toLocaleString('ja-JP', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
};

export const BottomFormworkPanel: React.FC = () => {
    const { currentProject, calculationResult, selectedMemberIds, setSelection, setCurrentFloor } = useProjectStore();
    const [data, setData] = useState<BottomFormworkResponse | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [loading, setLoading] = useState(false);
    const [reload, setReload] = useState(0);
    const [floorId, setFloorId] = useState('');
    const [memberType, setMemberType] = useState('');
    const projectId = currentProject?.id;

    useEffect(() => { setFloorId(''); setMemberType(''); }, [projectId]);

    useEffect(() => {
        let cancelled = false;
        setData(null);
        setError(null);
        if (!projectId) { setLoading(false); return; }
        setLoading(true);
        bottomFormworkApi.get(projectId).then(result => {
            if (!cancelled) setData(result);
        }).catch(e => {
            if (!cancelled) setError(formatApiError(e));
        }).finally(() => {
            if (!cancelled) setLoading(false);
        });
        return () => { cancelled = true; };
    }, [projectId, currentProject, calculationResult, reload]);

    const visible = useMemo(() => (data?.rows ?? []).filter(row =>
        (!floorId || row.floor_id === floorId) && (!memberType || row.member_type === memberType)),
    [data, floorId, memberType]);
    // 境をまたぐ部材は拾う工区の側の面積（案件全体の合計と同じ取り分）
    const known = visible.reduce((sum, row) => sum + (row.zone_net_area_m2 ?? row.bottom_formwork.net_area_m2 ?? 0), 0);
    const zone = data?.work_zone;
    const missing = visible.filter(row => row.bottom_formwork.net_area_m2 === null).length;
    const stale = Boolean(data?.stale_warning || currentProject?.calculation_stale_at);
    const coverageIncomplete = data?.drawing_coverage?.status === 'partial';

    return <div className="flex-1 overflow-auto p-3 text-xs text-zinc-200" aria-label="底受け面積">
        <div className="flex flex-wrap items-center gap-3 mb-2">
            <strong>底受け面積（㎡）</strong>
            <span className="text-zinc-400">採用計算の下面内訳（安全係数適用前）。側面・上面を除きます。</span>
            <button className="px-2 py-1 bg-zinc-700 rounded disabled:opacity-50" disabled={loading || !projectId}
                onClick={() => setReload(value => value + 1)}>再読み込み</button>
        </div>
        {loading && <p role="status">読み込み中…</p>}
        {error && <p role="alert" className="text-red-300">{error}</p>}
        {data && <>
            {stale && <p role="alert" className="text-amber-300 mb-2">
                {TERMS.staleDescription}
                {data.stale_warning?.reason_ja}
            </p>}
            {coverageIncomplete && data.drawing_coverage && <div role="alert" className="mb-2 space-y-1 text-amber-300" aria-label="底受けの図面照合未完了">
                <p>図面照合が未完了です。案件全体・階別・絞込の数量は既知分小計で、拾い漏れを含む総量は未確定です。</p>
                <p>図面未確認 {data.drawing_coverage.pending_page_count}頁・確認不能 {data.drawing_coverage.failed_page_count}頁（全{data.drawing_coverage.total_page_count}頁）</p>
                {data.drawing_coverage.issues.length > 0 && <ul className="list-disc pl-4">
                    {data.drawing_coverage.issues.map((issue, index) => <li key={index}>{issue}</li>)}
                </ul>}
            </div>}
            {zone && (zone.errors?.length ?? 0) > 0 && <p role="alert" className="text-amber-300 mb-2" aria-label="底受けの拾う範囲">
                工区の決めごとが読めません。両工区の合計のまま表示しています（画面「拾う工区」で決め直してください）。
            </p>}
            {zone && zone.selected && zone.selected !== 'both' && <p className="text-zinc-300 mb-2" aria-label="底受けの拾う範囲">
                拾う範囲：{zone.selected_label ?? zone.selected}。範囲外の部材 {zone.outside_count ?? 0}件は載せていません。境をまたぐ部材は拾う側の面積で数えます。
                {!zone.answered && <span className="text-amber-300">（確かめ待ち・仮の範囲）</span>}
            </p>}
            {data.summary.member_count === 0 ? <p>部材がありません。図面を取り込むか部材を登録してください。</p> : <>
                <div className="flex flex-wrap gap-4 mb-2" aria-live="polite">
                    <span>案件全体{data.summary.total_area_m2 === null || stale || coverageIncomplete ? 'の既知分小計' : '合計'}：
                        <strong>{area(data.summary.known_area_m2)} ㎡</strong>
                        {data.summary.unavailable_count > 0 && `（未確定 ${data.summary.unavailable_count}件）`}
                    </span>
                    <span>絞込{missing || stale || coverageIncomplete ? 'の既知分小計' : '合計'}：<strong>{area(known)} ㎡</strong>
                        {missing > 0 && `（未確定 ${missing}件）`}</span>
                </div>
                <div className="flex gap-2 mb-2">
                    <select aria-label="底受けの階で絞込" value={floorId} onChange={e => setFloorId(e.target.value)}
                        className="bg-zinc-800 border border-zinc-600 rounded p-1">
                        <option value="">全ての階</option>
                        {data.by_floor.map(floor => <option key={floor.floor_id} value={floor.floor_id}>{floor.floor_name}</option>)}
                    </select>
                    <select aria-label="底受けの部材種別で絞込" value={memberType} onChange={e => setMemberType(e.target.value)}
                        className="bg-zinc-800 border border-zinc-600 rounded p-1">
                        <option value="">全ての部材種別</option>
                        {Array.from(new Set(data.rows.map(row => row.member_type))).map(type => <option key={type} value={type}>{TYPE_LABELS[type] ?? type}</option>)}
                    </select>
                </div>
                <div className="flex flex-wrap gap-3 mb-2 text-zinc-400">
                    <span>階別（種別絞込前）：</span>
                    {data.by_floor.filter(floor => !floorId || floor.floor_id === floorId).map(floor => <span key={floor.floor_id}>
                        {floor.floor_name}{floor.total_area_m2 === null || stale || coverageIncomplete ? ' 既知分小計' : ' 合計'}：{area(floor.known_area_m2)} ㎡
                        {floor.unavailable_count > 0 && `（未確定 ${floor.unavailable_count}件）`}
                    </span>)}
                </div>
                {visible.length === 0 ? <p>絞り込み条件に合う部材がありません。</p> : <table className="w-full text-left">
                    <thead className="bg-zinc-800"><tr>
                        <th scope="col" className="p-2">階</th><th scope="col">種別</th><th scope="col">符号・図面で確認</th>
                        <th scope="col" className="text-right">底受け面積（㎡）</th><th scope="col" className="p-2">状態・内訳</th>
                    </tr></thead>
                    <tbody>{visible.map(row => {
                        const bottom = row.bottom_formwork;
                        return <tr key={row.member_id} className={`border-b border-zinc-700 ${selectedMemberIds.includes(row.member_id) ? 'bg-blue-950' : ''}`}>
                            <td className="p-2">{row.floor_name}</td><td>{TYPE_LABELS[row.member_type] ?? row.member_type}</td>
                            <td><button className="text-blue-300 underline" onClick={() => {
                                setCurrentFloor(row.floor_id); setSelection([row.member_id]);
                            }}>{row.member_name}</button></td>
                            <td className="text-right tabular-nums">{bottom.net_area_m2 === null ? '—' : area(row.zone_net_area_m2 ?? bottom.net_area_m2)}
                                {row.zone_net_area_m2 != null && <p className="text-zinc-400">境をまたぐ（部材全体 {area(bottom.net_area_m2 ?? 0)}）</p>}</td>
                            <td className="p-2">
                                <span>{bottom.status === 'unavailable' ? '要確認・未計算' : stale ? '要再計算' : bottom.status === 'excluded' ? '計算済み・対象外' : '計算済み'}</span>
                                {bottom.reason_codes.map(code => <p key={code} className="text-amber-200">{REASONS[code] ?? '計算根拠を確認してください'}</p>)}
                                <details><summary className="cursor-pointer text-zinc-400">面積の内訳</summary>
                                    {bottom.status === 'unavailable' && !bottom.calculation_run ? <p>下面の計算根拠が未保存です。</p> : <>
                                    <p>控除前下面：{area(bottom.gross_area_m2)} ㎡ / 接触控除：{area(bottom.contact_deduction_m2)} ㎡ / 開口控除：{area(bottom.opening_deduction_m2)} ㎡</p>
                                    {bottom.excluded_area_m2 > 0 && <p>算定対象から除外した下面：{area(bottom.excluded_area_m2)} ㎡</p>}
                                    <p>計算方法：{bottom.source === 'geometry_b' ? '幾何計算' : '積算式'}</p>
                                    </>}
                                </details>
                            </td>
                        </tr>;
                    })}</tbody>
                </table>}
            </>}
        </>}
    </div>;
};
