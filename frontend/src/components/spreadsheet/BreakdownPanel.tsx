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
 *
 * 2026-08-03 段階3-1: コア型枠の行が「部位グループ × 階 × 型枠区分」に割れたため、
 * 階 → 部位 の2段で折りたためるようにした。折りたたみは見た目だけの操作で、
 * 小計・合計は常に全行の積み上げ（畳んでも数量は減らない）。
 *
 * 2026-08-03 段階3-2: 支保工の階高区分を品質・寸法欄に併記する。
 * 階高が未入力の階は **区分を推測しない** ので「階高未設定」のバッジと件数の帯を出す。
 * 単価未設定の帯とは別建て（直し方が違う: 階の設定に階高を入れる / 単価マスタに入れる）。
 *
 * 2026-08-03 段階3-3: 補助項目（editable=true の行）の数量をここから直接上書きできる。
 * 補助項目の自動算出値は係数が暫定1.0で、打継目地棒と誘発目地棒は必ず同値になる。
 * 正しい係数はヒアリング待ちなので **値は推測で動かさず**、
 *   - 自動算出のままの行には「仮」の印を出す
 *   - 人が理由付きで直せるようにする（理由なしでは保存できない）
 * の2つで対応する。上書きした行は自動算出値を併記して、元の値を消さない。
 *
 * 2026-11-11 型枠の区分（面ごと）: 「型枠の区分と範囲」の画面をここから開く。
 * 区分は面積を変えず、どの行へ入れるかだけを決めるので、保存できたら行を読み直す。
 * 「別の行にする」区分（デッキ・断熱兼用型枠など）を使っている案件だけ、型枠合計のすぐ下の帯に
 * 「在来型枠の合計」と区分ごとの合計を出す（型枠合計の内数。使っていない案件では出さない）。
 * 特殊型枠（溝・釜場など）がある案件では、その内訳の最後に特殊型枠の合計も出す
 * （在来型枠の合計 ＋ 別の行にする区分 ＋ 特殊型枠 ＝ 型枠合計）。
 * 底面の面積が分からず底面の区分へ分けられなかった部材は、件数を出す（推測で分けない）。
 * 通り芯の範囲を判定できず決まりを当てられなかった部材も、件数を出す（既定の区分に入れたままにする）。
 * 見出しの帯（説明・件数の知らせ・型枠合計）は変えていない。
 */
import { TERMS } from '@/constants/terms';
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { toast } from 'sonner';
import {
    auxiliaryItemsApi, breakdownApi, BreakdownClassTotal, BreakdownRow, BreakdownSection,
} from '@/services/api';
import { useProjectStore } from '@/store/useProjectStore';
import { formatApiError, notifyApiError } from '@/constants/errorMessages';
import { AdditionalItemsSection } from '@/components/properties/AdditionalItemsSection';
import { FaceClassesDialog } from '@/features/face-classes/FaceClassesDialog';

interface Props {
    /** 行の部材を部材一覧タブで絞り込んで見せる（呼び出し側でタブを切り替える） */
    onInspectMembers: (memberIds: string[]) => void;
}

/** 階 → 部位 の2段グループ（表示のためだけの入れ子。数量は行の値をそのまま足す） */
interface PartGroup {
    key: string;
    label: string;
    rows: BreakdownRow[];
    subtotal: number;
    memberIds: string[];
}
interface FloorGroup {
    key: string;
    label: string;
    parts: PartGroup[];
    subtotal: number;
    memberIds: string[];
}

const sum = (values: number[]) => values.reduce((a, b) => a + b, 0);

/**
 * 行を 階 → 部位 にまとめる。並べ替えはしない
 * （並び順はバックエンドが決めた順＝Excel と同じ順。ここで並べ替えると出力と食い違う）
 */
function groupRows(rows: BreakdownRow[]): FloorGroup[] {
    const floors: FloorGroup[] = [];
    for (const r of rows) {
        const floorKey = r.floor_id ?? '__nofloor__';
        let floor = floors.length > 0 && floors[floors.length - 1].key === floorKey
            ? floors[floors.length - 1] : undefined;
        if (!floor) {
            floor = {
                key: floorKey,
                label: r.floor_name ?? '',
                parts: [], subtotal: 0, memberIds: [],
            };
            floors.push(floor);
        }
        const partKey = r.part_group ?? '__nopart__';
        let part = floor.parts.length > 0 && floor.parts[floor.parts.length - 1].key === partKey
            ? floor.parts[floor.parts.length - 1] : undefined;
        if (!part) {
            part = {
                key: partKey,
                label: r.part_group_label ?? r.name,
                rows: [], subtotal: 0, memberIds: [],
            };
            floor.parts.push(part);
        }
        part.rows.push(r);
    }
    for (const floor of floors) {
        for (const part of floor.parts) {
            part.subtotal = sum(part.rows.map(r => r.quantity));
            part.memberIds = part.rows.flatMap(r => r.member_ids);
        }
        floor.subtotal = sum(floor.parts.map(p => p.subtotal));
        floor.memberIds = floor.parts.flatMap(p => p.memberIds);
    }
    return floors;
}

export const BreakdownPanel: React.FC<Props> = ({ onInspectMembers }) => {
    const { currentProject, currentFloorId, selectedMemberIds, setSelection } = useProjectStore();
    const [sections, setSections] = useState<BreakdownSection[]>([]);
    const [total, setTotal] = useState<number | null>(null);
    // 型枠の区分（面ごと・2026-11-11）。「別の行にする」区分を使っている案件だけ中身が入る
    const [separateClasses, setSeparateClasses] = useState<BreakdownClassTotal[]>([]);
    const [conventionalTotal, setConventionalTotal] = useState<number | null>(null);
    // 特殊型枠（溝・釜場など。内訳書では別の節）の合計。在来型枠の合計にも、別の行にする区分にも入っていない
    const [specialTotal, setSpecialTotal] = useState(0);
    // 底面の面積が分からず、底面の区分へ分けられなかった部材の数（側面の区分の行に入っている）
    const [unsplitMembers, setUnsplitMembers] = useState(0);
    // 通り芯の範囲を判定できず、決まりを当てられなかった部材の数（既定の区分の行に入っている）
    const [undecidedRuleMembers, setUndecidedRuleMembers] = useState(0);
    const [faceClassesOpen, setFaceClassesOpen] = useState(false);
    // 金額が出ない行の数（Excel 冒頭サマリと同じ数＝単価未登録＋単価0円）。
    // 0 円で合計に入る取りこぼしを画面でも見せる
    const [missingPriceCount, setMissingPriceCount] = useState(0);
    // 階高が入っていない行の数（2026-08-03 段階3-2）。単価未設定と**分けて**持つ
    // ＝直し方が違う（階の設定に階高を入れる / 単価マスタに単価を入れる）
    const [heightMissingCount, setHeightMissingCount] = useState(0);
    // いまの階高区分の刻み（暫定値）。文言はサーバが持つ＝設定を変えれば表示も追随する
    const [bandsNote, setBandsNote] = useState('');
    // 労務比率が入っていない行の数（2026-08-03 段階3-5）。単価未設定・階高未設定と
    // **分けて**持つ（直す場所が違う＝単価マスタの労務比率列）。
    // 1行でも欠けると法定福利費が計上できない＝Excel と同じ判定をサーバから受け取る
    const [laborMissingCount, setLaborMissingCount] = useState(0);
    const [welfareBlocked, setWelfareBlocked] = useState(false);
    const [welfareNote, setWelfareNote] = useState('');
    // 安全衛生経費の案内（2026-08-12 G-3）。金額でなく「率を入れる場所」を伝える
    const [safetyCostNote, setSafetyCostNote] = useState('');
    // 「どの行に労務比率を入れれば直るか」。比率はフォールバックしないので、
    // 件数だけ出しても人は直せない（文言はサーバが持つ＝Excel と同じ直し方を出す）
    const [laborHint, setLaborHint] = useState('');
    const [laborTotal, setLaborTotal] = useState<number | null>(null);
    // 歩掛（2026-08-12 G-3）。労務比率未設定と**別に**持つ＝直す場所が違う
    // （単価マスタの「労務単価」1行に円/人日を入れれば、歩掛のある行が全部直る）
    const [laborUnitPriceMissingCount, setLaborUnitPriceMissingCount] = useState(0);
    const [laborUnitPriceHint, setLaborUnitPriceHint] = useState('');
    // 延べ人工の合計（人日）。歩掛が1行も入っていなければ null＝「0 人工」と書かない
    const [manDaysTotal, setManDaysTotal] = useState<number | null>(null);
    const [isLoading, setIsLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);
    // 「保存されている数量は現在の入力より古い」の警告（2026-08-03 段階4 是正）。
    // 段階4-6 は印を立てる仕組みを作ったが帳票側に警告が1つも無く、
    // 古い案件でも内訳書が無警告で出せた。**人が見る唯一の内訳書表示**なので
    // ここに出す（応答ヘッダだけでは人の目に入らない）
    const [staleWarning, setStaleWarning] =
        useState<{ reason_ja?: string; message_ja?: string } | null>(null);
    // 折りたたんでいるキー（既定は全展開＝まず全部見せる。隠すのは人が選んだときだけ）
    const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
    // 数量を編集中の行（補助項目のみ）。1度に1行だけ開く
    const [editing, setEditing] = useState<
        { key: string; quantity: string; reason: string } | null>(null);
    const [isSaving, setIsSaving] = useState(false);

    const load = useCallback(async () => {
        if (!currentProject) return;
        setIsLoading(true);
        setError(null);
        try {
            const data = await breakdownApi.rows(currentProject.id);
            setSections(data.sections);
            setTotal(data.total_formwork);
            setSeparateClasses(data.separate_classes ?? []);
            setConventionalTotal(data.conventional_total ?? null);
            setSpecialTotal(data.special_total ?? 0);
            setUnsplitMembers(data.face_classes?.unsplit_members ?? 0);
            setUndecidedRuleMembers(data.face_classes?.undecided_rule_members ?? 0);
            setMissingPriceCount(data.unit_price_missing_count ?? 0);
            setHeightMissingCount(data.support_height_missing_count ?? 0);
            setBandsNote(data.support_height_bands_note ?? '');
            setLaborMissingCount(data.labor_ratio_missing_count ?? 0);
            setWelfareBlocked(data.legal_welfare_blocked ?? false);
            setWelfareNote(data.legal_welfare_note ?? '');
            setSafetyCostNote(data.safety_cost_note ?? '');
            setLaborHint(data.labor_ratio_hint ?? '');
            setLaborTotal(data.labor_total ?? null);
            setLaborUnitPriceMissingCount(data.labor_unit_price_missing_count ?? 0);
            setLaborUnitPriceHint(data.labor_unit_price_hint ?? '');
            setManDaysTotal(data.man_days_total ?? null);
            setStaleWarning(data.stale_warning ?? null);
        } catch (e) {
            // 2026-08-03 段階4 是正: 旧実装は catch でサーバの本文を捨て、
            // 汎用文言（「積算を実行してから再読み込みしてください」）に潰していた。
            // その案内はロック中・承認凍結中の部材には**効かない**
            //（積算しても数量が入らないので永久に 409 のまま）。
            // サーバは 409 の本文で「ロックを解除」「承認を取り消し」まで
            // 名指しするようになったので、そのまま画面に出す
            setError(formatApiError(e));
            setStaleWarning(null);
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

    const toggle = (key: string) => {
        setCollapsed(prev => {
            const next = new Set(prev);
            if (next.has(key)) next.delete(key); else next.add(key);
            return next;
        });
    };

    // --- 補助項目の上書き（段階3-3）---

    const startEdit = (r: BreakdownRow) => {
        if (!r.edit_key) return;
        setEditing({
            key: r.edit_key,
            // 既に上書き済みならその値を、まだなら自動算出値を初期値に置く
            quantity: String(r.quantity ?? ''),
            // 理由は前回の文言を引き継がない（毎回「なぜ今回そうしたか」を書かせる）
            reason: '',
        });
    };

    const saveOverride = async () => {
        if (!currentProject || !editing) return;
        const quantity = Number(editing.quantity);
        if (editing.quantity.trim() === '' || Number.isNaN(quantity)) {
            toast.error('数量は数値で入力してください');
            return;
        }
        if (quantity < 0) {
            toast.error('数量に負の値は入力できません');
            return;
        }
        // 理由なしの上書きは作らせない（金額を動かす操作の根拠を必ず残す）
        if (!editing.reason.trim()) {
            toast.error('上書きの理由を入力してください');
            return;
        }
        setIsSaving(true);
        try {
            await auxiliaryItemsApi.setOverride(
                currentProject.id, editing.key, quantity, editing.reason.trim());
            setEditing(null);
            await load();   // 実効値はサーバが決める（画面で計算し直さない）
            toast.success(`「${editing.key}」を ${quantity} に上書きしました`);
        } catch (e) {
            notifyApiError(e, { fallback: '上書きを保存できませんでした' });
        } finally {
            setIsSaving(false);
        }
    };

    const clearOverride = async (r: BreakdownRow) => {
        if (!currentProject || !r.edit_key) return;
        setIsSaving(true);
        try {
            await auxiliaryItemsApi.clearOverride(currentProject.id, r.edit_key);
            setEditing(null);
            await load();
            toast.success(`「${r.edit_key}」の上書きを解除しました（自動算出に戻ります）`);
        } catch (e) {
            notifyApiError(e, { fallback: '上書きを解除できませんでした' });
        } finally {
            setIsSaving(false);
        }
    };

    // コア型枠だけ 階 → 部位 の入れ子で描く。他セクションは従来どおり平らな表
    const coreSection = sections.find(s => s.key === 'core');
    const coreFloors = useMemo(
        () => (coreSection ? groupRows(coreSection.rows) : []), [coreSection]);
    const hasFloors = coreFloors.some(f => f.label !== '');
    const allGroupKeys = useMemo(
        () => coreFloors.flatMap(f => [`f:${f.key}`, ...f.parts.map(p => `p:${f.key}:${p.key}`)]),
        [coreFloors]);

    const selectedSet = new Set(selectedMemberIds);

    /** 単価セル（未設定は赤バッジ・旧キーに落ちた行はその旨を出す） */
    const priceCell = (r: BreakdownRow) => {
        if (r.unit_price_missing) {
            return (
                <span
                    className="px-1.5 py-0.5 rounded bg-red-950/60 border border-red-800 text-red-200 font-sans"
                    title={r.unit_price_note === '単価0円'
                        ? '単価マスタに 0 円が登録されています。この行の金額は 0 円で合計に入ります'
                        : '単価マスタ未登録。この行の金額は 0 円で合計に入ります'}
                >
                    {r.unit_price_note ?? '未設定'}
                </span>
            );
        }
        return (
            <span
                className={r.unit_price_is_fallback ? 'text-amber-300' : undefined}
                title={r.unit_price_is_fallback
                    ? `部位別の単価（${r.unit_price_key_expected}）は未登録のため、`
                    + `部位を問わない単価（${r.unit_price_key}）を適用しています`
                    : (r.unit_price_key ?? undefined)}
            >
                {r.unit_price?.toLocaleString() ?? '—'}
                {r.unit_price_is_fallback && <span className="ml-1 text-[10px]">部位共通</span>}
            </span>
        );
    };

    /** 労務費セル（2026-08-03 段階3-5）。比率が未設定なら金額でなく理由を出す
     *
     * 0 円と書かないのが肝。0 は「労務費が 0 円の項目」と読めてしまい、
     * 比率の入力漏れが数字の上から消える（＝法定福利費が黙って過小になる）。
     */
    const laborCell = (r: BreakdownRow) => {
        // 歩掛はあるが労務単価が未設定（2026-08-12 G-3）。直す場所は労務比率ではなく
        // 単価マスタの「労務単価」1行なので、文言を分ける
        if (r.labor_unit_price_missing) {
            return (
                <span
                    className="px-1.5 py-0.5 rounded bg-amber-950/60 border border-amber-700 text-amber-200 font-sans text-[11px]"
                    title={'単価マスタの「労務単価」（円/人日）が未設定です。'
                        + `\n歩掛 ${r.productivity} は入っているので、労務単価を入れれば`
                        + '「労務単価 × 歩掛 × 数量」で労務費が出ます。'}
                >
                    労務単価未設定
                </span>
            );
        }
        if (r.labor_ratio_missing) {
            // 比率はフォールバックしない＝「部位共通に入れれば全部に効く」は成り立たない。
            // どの行に入れれば直るか（単価が当たったキー）をここで名指しする
            return (
                <span
                    className="px-1.5 py-0.5 rounded bg-amber-950/60 border border-amber-700 text-amber-200 font-sans text-[11px]"
                    title={'単価マスタにこの単価の労務比率が入っていません。'
                        + '労務費が出せないため、法定福利費（労務費合計×率）を計上できません。'
                        + (r.labor_ratio_key
                            ? `\n入力する行: ${r.labor_ratio_key}`
                            : '\n先に単価を登録してください（単価が当たっていないため入力先の行が決まりません）')}
                >
                    労務比率未設定
                </span>
            );
        }
        if (r.labor_cost == null) return <span className="text-zinc-600">—</span>;
        // 歩掛で出した行は、制度が併記を求める歩掛と延べ人工をその場に出す
        // （どちらの式で出したかが金額の隣で読める＝黙って式が変わらない）
        if (r.labor_basis === 'productivity') {
            return (
                <span
                    title={`労務単価 × 歩掛 ${r.productivity} × 数量`
                        + (r.labor_ratio_ignored
                            ? '\n労務比率も入力されていますが、制度の式である歩掛を採用しています'
                            : '')}
                >
                    {Math.round(r.labor_cost).toLocaleString()}
                    {r.man_days != null && (
                        <span className="block text-[10px] text-zinc-500">
                            {r.man_days.toLocaleString()} 人日（歩掛 {r.productivity}）
                        </span>
                    )}
                </span>
            );
        }
        return (
            <span title={`労務比率 ${r.labor_ratio}（金額 × 労務比率）`}>
                {Math.round(r.labor_cost).toLocaleString()}
            </span>
        );
    };

    /** 数量がどう決まったかの説明（自動算出のままなら「仮」・上書き済みなら誰がなぜ） */
    const originCell = (r: BreakdownRow) => {
        if (r.is_overridden) {
            return (
                <span className="flex items-center gap-2 flex-wrap">
                    <span
                        className="px-1.5 py-0.5 rounded bg-blue-950/60 border border-blue-700 text-blue-200"
                        title={r.remark || undefined}
                    >
                        人が上書き
                    </span>
                    <span className="text-zinc-400">{r.override_reason}</span>
                    <span className="text-zinc-600">
                        （自動算出は {r.auto_quantity} {r.unit}
                        {r.overridden_by_name ? ` / ${r.overridden_by_name}` : ''}）
                    </span>
                </span>
            );
        }
        return (
            <span className="flex items-center gap-2 flex-wrap">
                {r.provisional && (
                    <span
                        className="px-1.5 py-0.5 rounded bg-amber-950/60 border border-amber-700 text-amber-200"
                        title={r.provisional_note ?? undefined}
                    >
                        仮
                    </span>
                )}
                <span className="text-zinc-500">
                    {r.provisional_note ?? '自動算出（部材に紐づきません）'}
                </span>
            </span>
        );
    };

    /** 数量の上書き入力（補助項目のみ）。理由が空のままでは保存させない */
    const editRow = (r: BreakdownRow, key: string) => (
        <tr key={`${key}-edit`} className="bg-zinc-900/80 border-b border-zinc-800">
            <td colSpan={7} className="px-3 py-2">
                <div className="flex items-center gap-2 flex-wrap">
                    <span className="text-zinc-300">{r.name} の数量を上書き</span>
                    <input
                        type="number"
                        step="0.01"
                        min="0"
                        aria-label="上書きする数量"
                        value={editing?.quantity ?? ''}
                        onChange={(e) => setEditing(prev =>
                            prev ? { ...prev, quantity: e.target.value } : prev)}
                        className="w-28 px-2 py-1 bg-zinc-950 border border-zinc-700 rounded text-right font-mono text-zinc-100"
                    />
                    <span className="text-zinc-500">{r.unit}</span>
                    <input
                        type="text"
                        aria-label="上書きの理由"
                        placeholder="理由（必須）例: 打継の実配置から拾い直し"
                        value={editing?.reason ?? ''}
                        onChange={(e) => setEditing(prev =>
                            prev ? { ...prev, reason: e.target.value } : prev)}
                        className="flex-1 min-w-[16rem] px-2 py-1 bg-zinc-950 border border-zinc-700 rounded text-zinc-100"
                    />
                    <button
                        onClick={saveOverride}
                        disabled={isSaving}
                        className="px-2 py-1 bg-blue-700 hover:bg-blue-600 rounded text-zinc-100 disabled:opacity-50"
                    >
                        保存
                    </button>
                    <button
                        onClick={() => setEditing(null)}
                        disabled={isSaving}
                        className="px-2 py-1 bg-zinc-800 hover:bg-zinc-700 rounded text-zinc-300 disabled:opacity-50"
                    >
                        キャンセル
                    </button>
                    {r.is_overridden && (
                        <button
                            onClick={() => clearOverride(r)}
                            disabled={isSaving}
                            className="px-2 py-1 bg-zinc-800 hover:bg-zinc-700 rounded text-amber-200 disabled:opacity-50"
                            title={`自動算出値（${r.auto_quantity} ${r.unit}）に戻します`}
                        >
                            上書きを解除
                        </button>
                    )}
                </div>
                <div className="mt-1 text-[11px] text-zinc-500">
                    自動算出値 {r.auto_quantity} {r.unit}（{r.auto_basis}）は消えません。
                    理由は内訳書の根拠欄と操作履歴に残ります。
                </div>
            </td>
        </tr>
    );

    /** 明細行（型枠区分の粒度）。クリックで部材をハイライト */
    const dataRow = (r: BreakdownRow, key: string, indent: boolean) => {
        const visible = r.traceable ? idsOnCurrentFloor(r.member_ids) : [];
        const isActive = visible.length > 0 && visible.every(id => selectedSet.has(id));
        const isEditing = !!(r.editable && editing && editing.key === r.edit_key);
        const row = (
            <tr
                key={key}
                onClick={() => r.traceable && handleRowClick(r.member_ids, `${r.name} ${r.spec}`.trim())}
                className={`border-b border-zinc-800/60 ${r.traceable
                    ? 'cursor-pointer hover:bg-blue-950/40'
                    : 'text-zinc-500'} ${isActive ? 'bg-blue-900/40' : ''}`}
                title={r.traceable
                    ? 'クリックでこの行の部材を図面上にハイライト'
                    : 'この行は個別部材でなく合計から自動算出される項目です'}
            >
                <td className={`px-3 py-1.5 ${indent ? 'pl-10' : ''}`}>{r.name}</td>
                <td className="px-3 py-1.5 text-zinc-400">
                    {r.spec}
                    {/* 階高が入っていない行（2026-08-03 段階3-2）。
                        区分を推測で埋めないので、この行は階高を問わない単価で計上されている */}
                    {r.support_height_missing && (
                        <span
                            className="ml-2 px-1.5 py-0.5 rounded bg-amber-950/60 border border-amber-700 text-amber-200 font-sans text-[11px]"
                            title={'この階の階高が未入力のため、支保工の階高区分が単価に効いていません。'
                                + '階の設定で階高を入力してください（標高の差から推測はしません）'}
                        >
                            階高未設定
                        </span>
                    )}
                </td>
                <td className="px-3 py-1.5 text-right font-mono">
                    <span className={r.is_overridden ? 'text-blue-200 font-bold' : undefined}>
                        {typeof r.quantity === 'number' ? r.quantity.toFixed(2) : r.quantity}
                    </span>
                    {r.editable && (
                        <button
                            onClick={(e) => { e.stopPropagation(); startEdit(r); }}
                            className="ml-2 px-1.5 py-0.5 bg-zinc-800 hover:bg-zinc-700 rounded text-zinc-300"
                            title={`${r.name} の数量を人が上書きする（理由が必要です）`}
                            aria-label={`${r.name} の数量を上書き`}
                        >
                            ✎ 上書き
                        </button>
                    )}
                </td>
                <td className="px-3 py-1.5 text-zinc-400">{r.unit}</td>
                <td className="px-3 py-1.5 text-right font-mono text-zinc-400">{priceCell(r)}</td>
                <td className="px-3 py-1.5 text-right font-mono text-zinc-400">{laborCell(r)}</td>
                <td className="px-3 py-1.5">
                    {r.traceable ? (
                        <span className="flex items-center gap-2">
                            <span className="text-blue-300">部材 {r.member_ids.length} 件の合計</span>
                            <button
                                onClick={(e) => { e.stopPropagation(); onInspectMembers(r.member_ids); }}
                                className="px-1.5 py-0.5 bg-zinc-800 hover:bg-zinc-700 rounded text-zinc-300"
                                title="この行の部材を表で確認する"
                            >
                                📋 表で確認
                            </button>
                        </span>
                    ) : (
                        originCell(r)
                    )}
                </td>
            </tr>
        );
        if (!isEditing) return row;
        return (
            <React.Fragment key={`${key}-wrap`}>
                {row}
                {editRow(r, key)}
            </React.Fragment>
        );
    };

    return (
        <div className="flex-1 overflow-auto bg-zinc-950">
            <div className="flex items-center justify-between px-3 py-2 border-b border-zinc-800 sticky top-0 bg-zinc-950 z-10">
                <div className="text-xs text-zinc-400">
                    出力する内訳書と同じ行です。行をクリックすると、その数量を作った部材が図面上で光ります。
                    「仮」の付いた補助項目は ✎ から理由付きで上書きできます。
                </div>
                <div className="flex items-center gap-3">
                    {allGroupKeys.length > 0 && (
                        <div className="flex items-center gap-1">
                            <button
                                onClick={() => setCollapsed(new Set(allGroupKeys))}
                                className="px-2 py-0.5 text-xs bg-zinc-800 hover:bg-zinc-700 rounded text-zinc-300"
                                title="階・部位をすべて折りたたむ（数量は変わりません）"
                            >
                                ▸ 全て折りたたむ
                            </button>
                            <button
                                onClick={() => setCollapsed(new Set())}
                                className="px-2 py-0.5 text-xs bg-zinc-800 hover:bg-zinc-700 rounded text-zinc-300"
                                title="すべて展開する"
                            >
                                ▾ 全て展開
                            </button>
                        </div>
                    )}
                    {missingPriceCount > 0 && (
                        // 2026-08-11 UX検査: 「何が起きているか」は書いてあったが
                        // **どこで直すか**が無く、利用者はここで止まっていた。
                        // 押せば単価の画面へ直行する（別タブ＝作業中の画面を失わない）
                        <a
                            href="/admin?tab=prices"
                            target="_blank"
                            rel="noopener noreferrer"
                            className="text-xs px-2 py-0.5 rounded bg-red-950/60 border border-red-800 text-red-200
                                       hover:bg-red-900/70 hover:border-red-600 transition-colors no-underline"
                            title="単価が未登録、または 0 円で登録されている行です。金額は 0 円として小計・合計に入ります。押すと単価の設定画面を開きます"
                        >
                            ⚠ 単価未設定・0円 <span className="font-bold">{missingPriceCount}</span> 件（金額未計上）
                            <span className="ml-1 underline">単価を設定する →</span>
                        </a>
                    )}
                    {/* 階高未設定（2026-08-03 段階3-2）。単価未設定と別の帯にする＝直し方が違う */}
                    {heightMissingCount > 0 && (
                        <div
                            className="text-xs px-2 py-0.5 rounded bg-amber-950/60 border border-amber-700 text-amber-200"
                            title={'階高が未入力の階があります。支保工の階高区分の単価が使われず、'
                                + '階高を問わない単価で計上されています。左の階一覧から階高を入力してください'
                                + '（標高の差からの推測はしません）'}
                        >
                            ⚠ 階高未設定 <span className="font-bold">{heightMissingCount}</span> 件（階高区分の単価が未適用）
                        </div>
                    )}
                    {/* 労務比率未設定（2026-08-03 段階3-5）。単価未設定・階高未設定と別の帯にする
                        ＝直す場所が違う（単価マスタの労務比率列）。
                        法定福利費は労務費合計×率で出すため、欠けている間は計上しない */}
                    {/* 労務単価未設定（2026-08-12 G-3）。労務比率の帯と分ける
                        ＝直す場所が違う（単価マスタの「労務単価」1行） */}
                    {laborUnitPriceMissingCount > 0 && (
                        <a
                            href="/admin?tab=prices"
                            target="_blank"
                            rel="noopener noreferrer"
                            className="text-xs px-2 py-0.5 rounded bg-amber-950/60 border border-amber-700 text-amber-200
                                       hover:bg-amber-900/70 hover:border-amber-500 transition-colors no-underline"
                            title={laborUnitPriceHint
                                   + '\n押すと単価の設定画面（先頭の「労務単価」の行）を開きます'}
                        >
                            ⚠ 労務単価未設定
                            <span className="font-bold"> {laborUnitPriceMissingCount}</span> 行
                            （歩掛のある行の労務費が未計上）
                            <span className="ml-1 underline">労務単価を入力する →</span>
                        </a>
                    )}
                    {/* 労務比率の帯は「比率が原因のとき」だけ出す。労務単価が原因なのに
                        「労務比率を入力してください」と出すと、入れても直らない場所を
                        製品が名指しすることになる */}
                    {(laborMissingCount > 0
                      || (welfareBlocked && laborUnitPriceMissingCount === 0)) ? (
                        <a
                            href="/admin?tab=prices"
                            target="_blank"
                            rel="noopener noreferrer"
                            className="text-xs px-2 py-0.5 rounded bg-amber-950/60 border border-amber-700 text-amber-200
                                       hover:bg-amber-900/70 hover:border-amber-500 transition-colors no-underline"
                            title={(laborHint ? `${welfareNote}\n${laborHint}` : welfareNote)
                                   + '\n押すと単価の設定画面（労務比率の列）を開きます'}
                        >
                            ⚠ 労務比率未設定
                            {laborMissingCount > 0 && (
                                <> <span className="font-bold">{laborMissingCount}</span> 件</>
                            )}
                            （法定福利費が未計上）
                            {/* どの行に入れれば直るか。比率はフォールバックしないので、
                                件数だけでは約400行のカタログから当たりキーを探せない */}
                            {laborHint && (
                                <span className="ml-1 font-mono text-[10px] text-amber-300/90">
                                    {laborHint}
                                </span>
                            )}
                            <span className="ml-1 underline">労務比率を入力する →</span>
                        </a>
                    ) : null}
                    {manDaysTotal != null && (
                        <div className="text-xs text-zinc-300"
                             title="延べ人工（歩掛 × 数量の合計）。制度は労務費と併せて歩掛を示すことを求めている">
                            延べ人工 <span className="font-bold text-zinc-100">{manDaysTotal.toLocaleString()}</span> 人日
                        </div>
                    )}
                    {laborTotal != null && (
                        <div className="text-xs text-zinc-300" title="法定福利費の課税標準（労務費合計）">
                            労務費 <span className="font-bold text-zinc-100">{laborTotal.toLocaleString()}</span> 円
                        </div>
                    )}
                    {/* 安全衛生経費（2026-08-12 G-3）。率は Excel を開いた人がその場で
                        入れる値なので画面では金額を出せない。それでも **行が Excel に
                        あること** を画面が言わないと「画面に無い＝この経費は無い」と
                        読まれ、Excel と食い違う */}
                    {safetyCostNote && (
                        <div
                            className="text-xs px-2 py-0.5 rounded bg-zinc-800/70 border border-zinc-600 text-zinc-300"
                            title={safetyCostNote}
                        >
                            安全衛生経費は内訳書で率を入力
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

            {/* 型枠の区分（面ごと・2026-11-11）の帯。入口のボタンと、型枠合計の内訳（合計のすぐ下・右寄せ）。
                上の見出しの帯には足さない: 見出しの帯は折り返さない横並びで、1366 幅の既定の配置
                （表の領域 約 790px）では既に中身が詰まっている。ボタン 1 つで高さが 73px → 149px、
                件数の知らせが並ぶ案件では横にはみ出した（実測）。
                行が無い時（積算の前）も開ける＝先に区分と決まりを用意できる */}
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-1 border-b border-zinc-800 text-xs">
                <button
                    type="button"
                    onClick={() => setFaceClassesOpen(true)}
                    className="px-2 py-0.5 rounded border border-amber-600/70 bg-amber-500/10 text-amber-100 hover:bg-amber-500/20 whitespace-nowrap"
                    title={'型枠の区分（普通・打放・デッキなど）の一覧と、階・通り芯の範囲・符号でまとめて指定する決まりを開きます。'
                        + '区分は面積を変えません。内訳のどの行へ入れるかを決めます'}
                >
                    型枠の区分と範囲
                </button>
                {/* 「別の行にする」区分を使っている案件だけ、型枠合計の内訳を出す（内訳書の
                    「うち 在来型枠の合計」「うち <区分>」と同じ数字）。使っていない案件では、何の画面かの説明だけ */}
                {separateClasses.length > 0 ? (
                    <div
                        role="group"
                        aria-label="型枠合計の内訳"
                        className="flex min-w-0 flex-1 flex-wrap items-center justify-end gap-x-2 text-[11px] text-zinc-300"
                        title={'型枠合計の内数です。「別の行にする」区分は、在来型枠の合計に入れていません'
                            + (specialTotal > 0 ? '。特殊型枠（溝・釜場など）も、在来型枠の合計に入れていません' : '')}
                    >
                        {/* 帳票の「うち 在来型枠の合計」と同じ言い方。1366 幅の既定の配置（帯の中 約 766px・
                            入口のボタンの右に約 640px）で、別の行にする区分が 3 つまでなら 1 行に収まるよう、
                            字を 1 段小さく・間を詰めてある（12px の字では約 680px になり、2 行に折り返して
                            画面の下端で切れた。2026-11-11 実画面で実測）。区分が多い・特殊型枠もある案件は 2 行になる */}
                        <span className="text-zinc-500">うち</span>
                        {conventionalTotal != null && (
                            <span className="whitespace-nowrap">
                                在来型枠の合計 <span className="font-bold text-zinc-100">{conventionalTotal.toFixed(2)}</span> m²
                            </span>
                        )}
                        {separateClasses.map(item => (
                            <span key={item.code} className="whitespace-nowrap">
                                {item.name} <span className="font-bold text-zinc-100">{item.formwork_area.toFixed(2)}</span> m²
                            </span>
                        ))}
                        {/* 特殊型枠は内訳書では別の節で、在来型枠の合計にも区分ごとの合計にも入っていない。
                            出さないと、内訳を足しても型枠合計にならない（在来 ＋ 別の行 ＋ 特殊 ＝ 型枠合計） */}
                        {specialTotal > 0 && (
                            <span className="whitespace-nowrap">
                                特殊型枠 <span className="font-bold text-zinc-100">{specialTotal.toFixed(2)}</span> m²
                            </span>
                        )}
                    </div>
                ) : (
                    <span className="text-zinc-500">
                        普通・打放・デッキなどの区分を、面（側面・底面）と範囲ごとに指定します。面積は変わりません
                    </span>
                )}
            </div>

            {error && (
                <div className="p-4 text-sm text-red-300 whitespace-pre-wrap">{error}</div>
            )}
            {!error && staleWarning && (
                <div className="mx-4 mt-3 rounded border border-amber-500/50 bg-amber-500/10
                    px-3 py-2 text-xs text-amber-200">
                    <span className="font-bold">⚠ {TERMS.stale}</span>
                    <span className="ml-2">{staleWarning.message_ja}</span>
                    {staleWarning.reason_ja && (
                        <span className="ml-2 text-amber-300">
                            （変更内容: {staleWarning.reason_ja}）
                        </span>
                    )}
                </div>
            )}
            {/* 面ごとの区分で、底面の分を分けられなかった部材（人が数量を固定した部材など）。
                推測で分けず、側面の区分の行に入れたまま件数を出す（帳票の前書きと同じ文） */}
            {!error && unsplitMembers > 0 && (
                <div role="note" className="mx-4 mt-3 rounded border border-amber-500/50 bg-amber-500/10
                    px-3 py-2 text-xs text-amber-200">
                    底面の面積が分からず、底面の区分へ分けていない部材 {unsplitMembers} 件（側面の区分に入れています）
                </div>
            )}
            {/* 通り芯の範囲を指定した決まりで、その階に指定の通り芯が無い・部材の位置が無い部材。
                当てはまるとも当てはまらないとも決めず、既定の区分の行に入れたまま件数を出す */}
            {!error && undecidedRuleMembers > 0 && (
                <div role="note" className="mx-4 mt-3 rounded border border-amber-500/50 bg-amber-500/10
                    px-3 py-2 text-xs text-amber-200">
                    通り芯の範囲を判定できず、決まりを当てていない部材 {undecidedRuleMembers} 件（既定の区分に入れています）
                </div>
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
                        <th className="text-left font-normal px-3 py-1.5 w-[20%]">名称</th>
                        <th className="text-left font-normal px-3 py-1.5 w-[22%]">品質・寸法</th>
                        <th className="text-right font-normal px-3 py-1.5 w-[11%]">数量</th>
                        <th className="text-left font-normal px-3 py-1.5 w-[5%]">単位</th>
                        <th className="text-right font-normal px-3 py-1.5 w-[10%]">単価</th>
                        {/* うち労務費（2026-08-03 段階3-5）。金額の内数＝合計に足す列ではない */}
                        <th className="text-right font-normal px-3 py-1.5 w-[10%]">うち労務費</th>
                        <th className="text-left font-normal px-3 py-1.5">根拠</th>
                    </tr>
                </thead>
                <tbody>
                    {sections.map(sec => (
                        <React.Fragment key={sec.key}>
                            <tr className="bg-zinc-900">
                                <td colSpan={7} className="px-3 py-1 font-bold text-amber-200/90">
                                    {sec.title}
                                    {sec.unit_price_missing_count > 0 && (
                                        <span className="ml-2 font-normal text-red-300">
                                            （単価未設定・0円 {sec.unit_price_missing_count} 件）
                                        </span>
                                    )}
                                    {sec.key === 'core' && (sec.support_height_missing_count ?? 0) > 0 && (
                                        <span className="ml-2 font-normal text-amber-300">
                                            （階高未設定 {sec.support_height_missing_count} 件）
                                        </span>
                                    )}
                                    {sec.key === 'core' && (
                                        <span
                                            className="ml-2 font-normal text-zinc-500"
                                            title={'部位グループは部材種別から機械的に決めています'
                                                + '（大梁・小梁のみ「梁」にまとめ、パラペット・手摺壁・擁壁は壁と分けています）。'
                                                + 'まとめ方は檀社長の単価表ヒアリング待ちの暫定です'}
                                        >
                                            部位の分け方は仮（要確認）
                                        </span>
                                    )}
                                    {sec.key === 'core' && bandsNote && (
                                        <span
                                            className="ml-2 font-normal text-zinc-500"
                                            title={'支保工の手間は階高で変わるため、階高区分ごとに単価を登録できます。'
                                                + '刻みは檀社長の単価表ヒアリング待ちの暫定で、設定で変更できます。'
                                                + '階高が未入力の階は区分を推測せず「階高未設定」として別掲します'}
                                        >
                                            {bandsNote}
                                        </span>
                                    )}
                                    {sec.key === 'auxiliary' && (
                                        <span
                                            className="ml-2 font-normal text-zinc-500"
                                            title={'補助項目の数量は係数 暫定1.0（面積・延長をそのまま計上）です。'
                                                + '打継目地棒と誘発目地棒はどちらも壁の水平延長のため必ず同値になります。'
                                                + '正しい係数は檀社長の単価表ヒアリング待ちのため、'
                                                + '実際の数量は ✎ から理由付きで上書きしてください'}
                                        >
                                            数量は仮（✎ で上書きできます）
                                        </span>
                                    )}
                                </td>
                            </tr>

                            {sec.key === 'core' ? (
                                coreFloors.map(floor => {
                                    const floorKey = `f:${floor.key}`;
                                    const floorOpen = !collapsed.has(floorKey);
                                    return (
                                        <React.Fragment key={floorKey}>
                                            {hasFloors && (
                                                <tr
                                                    className="bg-zinc-900/70 cursor-pointer hover:bg-zinc-800/70"
                                                    onClick={() => toggle(floorKey)}
                                                >
                                                    <td className="px-3 py-1 font-bold text-zinc-200" colSpan={2}>
                                                        {floorOpen ? '▾' : '▸'} {floor.label || '(階未設定)'}
                                                    </td>
                                                    <td className="px-3 py-1 text-right font-mono font-bold text-zinc-200">
                                                        {floor.subtotal.toFixed(2)}
                                                    </td>
                                                    <td className="px-3 py-1 text-zinc-400">m²</td>
                                                    <td colSpan={2} />
                                                    <td className="px-3 py-1 text-zinc-500">
                                                        部材 {floor.memberIds.length} 件
                                                    </td>
                                                </tr>
                                            )}

                                            {(!hasFloors || floorOpen) && floor.parts.map(part => {
                                                const partKey = `p:${floor.key}:${part.key}`;
                                                const partOpen = !collapsed.has(partKey);
                                                // 部位が付いていない行（旧形式の集計）は入れ子にせずそのまま出す
                                                if (part.key === '__nopart__') {
                                                    return part.rows.map((r, i) =>
                                                        dataRow(r, `${partKey}-${i}`, false));
                                                }
                                                return (
                                                    <React.Fragment key={partKey}>
                                                        <tr
                                                            className="bg-zinc-900/30 cursor-pointer hover:bg-zinc-800/50"
                                                            onClick={() => toggle(partKey)}
                                                        >
                                                            <td className="px-3 py-1 pl-6 text-zinc-300" colSpan={2}>
                                                                {partOpen ? '▾' : '▸'} {part.label}
                                                            </td>
                                                            <td className="px-3 py-1 text-right font-mono text-zinc-300">
                                                                {part.subtotal.toFixed(2)}
                                                            </td>
                                                            <td className="px-3 py-1 text-zinc-400">m²</td>
                                                            <td colSpan={2} />
                                                            <td className="px-3 py-1 text-zinc-500">
                                                                部材 {part.memberIds.length} 件
                                                            </td>
                                                        </tr>
                                                        {partOpen && part.rows.map((r, i) =>
                                                            dataRow(r, `${partKey}-${i}`, true))}
                                                    </React.Fragment>
                                                );
                                            })}
                                        </React.Fragment>
                                    );
                                })
                            ) : (
                                sec.rows.map((r, i) => dataRow(r, `${sec.key}-${i}`, false))
                            )}

                            {sec.subtotal != null && (
                                <tr className="bg-zinc-900/60 font-bold">
                                    <td className="px-3 py-1.5" colSpan={2}>{sec.title} 小計</td>
                                    <td className="px-3 py-1.5 text-right font-mono">{sec.subtotal.toFixed(2)}</td>
                                    <td className="px-3 py-1.5 text-zinc-400">{sec.subtotal_unit}</td>
                                    <td colSpan={3} />
                                </tr>
                            )}
                        </React.Fragment>
                    ))}
                </tbody>
            </table>

            {/* 別途計上の入力（2026-08-12 G-2）。
                足りない行に気づく場所（内訳書）と足す場所を同じにする。
                プロパティ欄に置くと部材を選ばないと辿り着けず、
                案件単位の項目なのに部材が要るという筋の悪さが残る
                （打込み金物手間が現にその状態） */}
            <AdditionalItemsSection onSaved={load} />

            {/* 型枠の区分と範囲（2026-11-11）。保存できたら行を読み直す（区分は行の分け方だけを変える） */}
            {faceClassesOpen && currentProject && (
                <FaceClassesDialog
                    // 案件が変わったら作り直す（前の案件の編集を持ち越さない）
                    key={currentProject.id}
                    projectId={currentProject.id}
                    approved={currentProject.settings?.status === 'approved'}
                    onClose={() => setFaceClassesOpen(false)}
                    onSaved={load}
                />
            )}
        </div>
    );
};
