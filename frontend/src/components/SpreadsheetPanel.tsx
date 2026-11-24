'use client';

import { notifyApiError } from '@/constants/errorMessages';
import React, { useMemo, useCallback, useRef } from 'react';
import {
    useReactTable,
    getCoreRowModel,
    getSortedRowModel,
    createColumnHelper,
    SortingState,
    Table,
} from '@tanstack/react-table';
import { toast } from 'sonner';
import { useProjectStore, Member, FormworkType, LocationType } from '@/store/useProjectStore';
import { HYBRID_B_TYPES } from '@/constants/calculation';
import {
    LENGTH_UNIT,
    MAX_HEIGHT_M,
    MAX_PLAN_DIMENSION_M,
    toMetersDisplay,
} from '@/constants/dimensions';
import { EditableCell } from './EditableCell';
import { membersApi } from '@/services/api';
import { AreaCell, AreaHeader } from './spreadsheet/AreaCell';
import { CalculationSummaryPanel } from './spreadsheet/CalculationSummaryPanel';
import { SpreadsheetTable } from './spreadsheet/SpreadsheetTable';
import { BulkEditModal } from './spreadsheet/BulkEditModal';
import { EmptyFloorPaste, MEMBER_TYPE_OPTIONS } from './spreadsheet/EmptyFloorPaste';
import { BreakdownPanel } from './spreadsheet/BreakdownPanel';
import { BottomFormworkPanel } from './spreadsheet/BottomFormworkPanel';
import toolbarStyles from './spreadsheet/SpreadsheetToolbar.module.css';
import { isMissingDimension, needsInputReview } from '@/utils/memberInputStatus';
import { normalizeNumericText, PLAIN_NUMBER } from '@/utils/numericText';

type RowMember = Member & { _isGroup?: boolean; _count?: number };
const columnHelper = createColumnHelper<RowMember>();

// 型枠区分セレクタの選択肢（S1-G: PropertyPanel の ClassificationSection と同じラベル）
const FORMWORK_TYPE_OPTIONS: { value: FormworkType; label: string }[] = [
    { value: 'NORMAL', label: '普通' },
    { value: 'EXPOSED', label: '打放' },
];

const LOCATION_TYPE_OPTIONS: { value: LocationType; label: string }[] = [
    { value: 'FOUNDATION', label: '基礎' },
    { value: 'ABOVE_GROUND', label: '地上' },
    { value: 'EQUIPMENT_FOUNDATION', label: '設備' },
];

// 貼り付けが展開する列を、表の左から右の順に並べたもの（2026-08-03 段階4-7）。
// 編集できない列（種別・型枠面積等）は Excel と同じく飛ばして次の編集列へ進む。
// この並びは表の列定義（下の columns）と同じ順序でなければならない
const PASTE_COLUMN_ORDER = [
    'name', 'width', 'depth', 'height', 'pos_x', 'pos_y', 'pos_z',
] as const;

// 数値として保存する列と、そのうち寸法（負・桁違いを弾く対象）
const NUMERIC_COLUMN_IDS = new Set<string>(PASTE_COLUMN_ORDER.filter(id => id !== 'name'));
const DIMENSION_COLUMN_IDS = new Set<string>(['width', 'depth', 'height']);

const COLUMN_LABELS_JA: Record<string, string> = {
    name: '名称', width: '幅', depth: '奥行', height: '高さ',
    pos_x: 'X', pos_y: 'Y', pos_z: 'Z',
};

/**
 * セル値の変換結果
 *
 * 判別可能ユニオン（{ok:true}|{ok:false}）にしないのは、この tsconfig が
 * strict:false ＝ strictNullChecks 無効で、ok による絞り込みが効かないため。
 */
interface CoerceResult {
    ok: boolean;
    /** ok=true のときの保存値 */
    value?: unknown;
    /** ok=false のときの拒否理由（そのまま人に見せる） */
    reason?: string;
}

/**
 * 表のセルに入った文字列を保存値へ変換する（単位は m）
 *
 * 変換できない値・範囲外の値は **理由つきで拒否**して、元の値を変えない。
 * 勝手に丸めたり 0 として扱ったりしない（推測で数量を動かさないため）。
 * 上限は「物理的にあり得ない値」を弾く暫定値で、部材型ごとの範囲は
 * バックエンド（src/api/members.py）が正典。ここは打った瞬間に気づかせる前段。
 */
export function coerceCellValue(columnId: string, raw: unknown): CoerceResult {
    if (columnId === 'name' && String(raw ?? '').trim() === '') {
        return { ok: false, reason: '名称を空にはできません' };
    }
    if (!NUMERIC_COLUMN_IDS.has(columnId)) return { ok: true, value: raw };

    const label = COLUMN_LABELS_JA[columnId] ?? columnId;
    const text = normalizeNumericText(raw);
    if (!PLAIN_NUMBER.test(text)) {
        return { ok: false, reason: `${label}「${text}」は数値として読めません` };
    }
    const num = Number(text);
    // 桁が多すぎると Infinity になり、保存本文では null に化ける
    if (!Number.isFinite(num)) {
        return { ok: false, reason: `${label} の値が大きすぎます` };
    }
    if (DIMENSION_COLUMN_IDS.has(columnId)) {
        // 座標は負を許す（アンカー基準の相対位置）が、寸法は負を取り得ない
        if (num < 0) {
            return { ok: false, reason: `${label} に負の値は指定できません（${num}）` };
        }
        const limit = columnId === 'height' ? MAX_HEIGHT_M : MAX_PLAN_DIMENSION_M;
        if (num > limit) {
            // 100 未満は mm 取り違えでなく単なる桁間違い（意味のない助言を出さない）
            const hint = num >= 100 && num / 1000 <= limit
                ? ` mm で入力していませんか（${num} mm なら ${num / 1000} と入力）。`
                : '';
            return {
                ok: false,
                reason: `${label} ${num} ${LENGTH_UNIT} は上限 ${limit} ${LENGTH_UNIT} を超えています。`
                    + `単位は ${LENGTH_UNIT} です。${hint}`,
            };
        }
    }
    return { ok: true, value: num };
}

// 寸法・位置の表示の値。未入力（null）は 0 と出さず空にする（「未入力」はセルが出す）
const metersOrEmpty = (value: unknown): number | null =>
    typeof value === 'number' ? toMetersDisplay(value) : null;

// 寸法は、寸法なしで作ると 0 で保存される（サーバーの部材作成）。0 が正当な部材型もあるので、
// 「必要なのに未入力か」の判定はサーバーの input_status に任せて、その時だけ空にする
const dimensionOrEmpty = (member: Member, field: 'width' | 'depth' | 'height', value: unknown): number | null =>
    isMissingDimension(member, field) ? null : metersOrEmpty(value);

// グループ表示の代表行の id。名称を変えると id も変わる（行が作り直される）
const groupRowId = (type: string, name: unknown) => `GROUP:${type}:${String(name)}`;

interface SpreadsheetPanelProps {
    /**
     * 表の横に置く欄（表を広げている間のプロパティ欄）。操作の帯の下に入れる。
     * 帯の幅が変わると折り返しの段数が変わって表が上下に動き、ダブルクリックの 2 回目が
     * 別の部材の行に当たる（2026-11-06 に実測）。帯は常に全幅のままにして表の位置を固定する
     */
    sidePanel?: React.ReactNode;
}

export const SpreadsheetPanel = ({ sidePanel }: SpreadsheetPanelProps) => {
    const [isGroupMode, setIsGroupMode] = React.useState(false);
    const [filterText, setFilterText] = React.useState('');
    const [filterType, setFilterType] = React.useState<string>('');
    const [isDeleting, setIsDeleting] = React.useState(false);
    const [isConfirming, setIsConfirming] = React.useState(false);
    const [showBulkEdit, setShowBulkEdit] = React.useState(false);
    // 高さの案内から開いた時の説明。ふつうの一括編集では出さない
    const [bulkEditHint, setBulkEditHint] = React.useState<string | null>(null);
    const [filterFormworkType, setFilterFormworkType] = React.useState<string>('');
    const [filterLocationType, setFilterLocationType] = React.useState<string>('');
    // 3-3 視覚トレーサビリティ: 内訳書タブと、内訳書の行から辿ってきた絞り込み
    const [activeTab, setActiveTab] = React.useState<'members' | 'breakdown' | 'bottom'>('members');
    // 「次にすること」から内訳書を開く合図
    const breakdownRequest = useProjectStore(s => s.breakdownRequest);
    const seenBreakdownRequest = React.useRef(breakdownRequest);
    React.useEffect(() => {
        if (breakdownRequest !== seenBreakdownRequest.current) setActiveTab('breakdown');
        seenBreakdownRequest.current = breakdownRequest;
    }, [breakdownRequest]);
    const [showSelectedOnly, setShowSelectedOnly] = React.useState(false);
    const [breakdownMemberIds, setBreakdownMemberIds] = React.useState<string[]>([]);
    // S8: 表の行数を超えた貼り付け行を「新しい部材」として追加する確認待ち
    // （旧実装は超過行を理由つきで捨てるだけ＝実案件で部材49件が投入不能だった）。
    // 種別は貼り付けデータに無いので人が選ぶ（推測で決めない）
    const [pendingNewRows, setPendingNewRows] = React.useState<
        Record<string, unknown>[] | null>(null);
    const [pendingNewType, setPendingNewType] = React.useState<string>('COL');
    const [creatingNewRows, setCreatingNewRows] = React.useState(false);

    const {
        currentProject,
        currentFloorId,
        selectedMemberIds,
        selectMember,
        setSelection,
        clearSelection,
        updateMember,
        updateMembersBy,
        updateMembersBatch,
        dropMemberHistory,
        deselectMember,
        fetchProject,
        // S1-1: AI Vision 確信度レビュー（store 経由・AIVisionImportPanel と共有）
        isAiReviewMode,
        confidenceThreshold,
        setAiReviewMode,
        setConfidenceThreshold,
        bulkConfirmMembers,
        // 表を画面いっぱいに広げる（2026-08-12 UX検査）
        isTableFocused,
        setTableFocused,
    } = useProjectStore();

    const rawData = useMemo(() => {
        if (!currentProject || !currentFloorId) return [] as RowMember[];
        const floor = currentProject.floors.find(f => f.id === currentFloorId);
        return floor ? (floor.members as RowMember[]) : ([] as RowMember[]);
    }, [currentProject, currentFloorId]);

    // フィルタリング適用
    const filteredData = useMemo(() => {
        let result = rawData;
        if (filterText) {
            const lowerFilter = filterText.toLowerCase();
            result = result.filter(m => m.name.toLowerCase().includes(lowerFilter));
        }
        if (filterType) {
            result = result.filter(m => m.type === filterType);
        }
        if (filterFormworkType) {
            result = result.filter(m => (m.formwork_type || 'NORMAL') === filterFormworkType);
        }
        if (filterLocationType) {
            result = result.filter(m => (m.location_type || 'ABOVE_GROUND') === filterLocationType);
        }
        // 高確信度でも入力確認や不足が残る部材を隠さない。
        if (isAiReviewMode) {
            result = result.filter(m => needsInputReview(m, confidenceThreshold));
        }
        // 3-3: 内訳書の行から「表で確認」で来た場合、その行の部材だけに絞る
        if (showSelectedOnly && breakdownMemberIds.length > 0) {
            const ids = new Set(breakdownMemberIds);
            result = result.filter(m => ids.has(m.id));
        }
        return result;
    }, [rawData, filterText, filterType, filterFormworkType, filterLocationType,
        isAiReviewMode, confidenceThreshold, showSelectedOnly, breakdownMemberIds]);

    const data = useMemo(() => {
        if (!isGroupMode) return filteredData;

        // Group by Name + Type
        const groups = new Map<string, Member[]>();
        filteredData.forEach(m => {
            const key = `${m.type}:${m.name}`;
            if (!groups.has(key)) groups.set(key, []);
            groups.get(key)!.push(m);
        });

        // Create representative members for groups
        return Array.from(groups.values()).map(group => {
            const rep = group[0];
            return {
                ...rep,
                id: groupRowId(rep.type, rep.name), // Virtual ID
                _count: group.length, // Store count
                _isGroup: true
            };
        });
    }, [filteredData, isGroupMode]);

    // 種別一覧を取得（フィルタ用）
    const memberTypes = useMemo(() => {
        const types = new Set(rawData.map(m => m.type));
        return Array.from(types).sort();
    }, [rawData]);

    // 一括選択/解除
    const handleSelectAll = useCallback((checked: boolean) => {
        if (checked) {
            data.forEach(m => {
                if (!m._isGroup) selectMember(m.id);
            });
        } else {
            clearSelection();
        }
    }, [data, selectMember, clearSelection]);

    // 根拠が揃った部材だけ明示確認。未入力の部材は個別照合へ残す。
    const handleBulkConfirm = useCallback(async () => {
        if (selectedMemberIds.length === 0) return;

        setIsConfirming(true);
        try {
            const result = await bulkConfirmMembers(selectedMemberIds);
            const message = `確認済み ${result.confirmed}件 / 失敗 ${result.failed}件 / 対象外 ${result.skipped}件`;
            if (result.failed || result.skipped) toast.warning(`${message}。未確認の部材は原図照合で不足を補ってください。`);
            else { toast.success(message); clearSelection(); }
        } catch (e: unknown) {
            notifyApiError(e, { fallback: '承認に失敗しました' });
        } finally {
            setIsConfirming(false);
        }
    }, [selectedMemberIds, bulkConfirmMembers, clearSelection]);

    // 一括削除（物理削除）。途中で失敗しても消した分は戻らないので、結果を数えて伝え、必ず取り直す
    const handleBulkDelete = useCallback(async () => {
        const ids = [...selectedMemberIds];
        if (ids.length === 0) return;
        if (!confirm(`${ids.length}件の部材を削除しますか？\nこの操作は取り消せません。`)) return;

        setIsDeleting(true);
        const deleted: string[] = [];
        let firstError: unknown = null;
        try {
            for (const id of ids) {
                try {
                    await membersApi.delete(id);
                    deleted.push(id);
                } catch (e: unknown) {
                    firstError = firstError ?? e;
                }
            }
            // 消した部材の取り消しの履歴を残すと、戻す操作が必ず失敗する
            if (deleted.length > 0) dropMemberHistory(deleted);
            if (firstError) {
                notifyApiError(firstError, {
                    prefix: `${ids.length} 件中 ${deleted.length} 件を削除しました。残りは削除できませんでした: `,
                    fallback: '削除に失敗しました',
                });
                deleted.forEach(deselectMember);
            } else {
                toast.success(`${ids.length} 件中 ${deleted.length} 件を削除しました`);
                clearSelection();
            }
            if (currentProject) await fetchProject(currentProject.id);
        } finally {
            setIsDeleting(false);
        }
    }, [selectedMemberIds, clearSelection, deselectMember, dropMemberHistory, currentProject, fetchProject]);

    // 検証済みの値を1行へ反映する。グループ化中の代表行は同名・同種別の全部材へ
    const applyRowUpdates = useCallback(async (
        rowData: RowMember, updates: Record<string, unknown>,
    ): Promise<boolean> => {
        if (isGroupMode && rowData._isGroup) {
            return updateMembersBy({ type: rowData.type, name: rowData.name }, updates);
        }
        return updateMember(rowData.id, updates);
    }, [isGroupMode, updateMember, updateMembersBy]);

    // 単一セルの確定（入力・セレクタ）。単位は m ＝ mm 変換はしない（2026-08-03 段階4-7）
    // 保存先は行 id で引く。行番号は並べ替え・絞り込み・再取得でずれるので使わない
    // （別の部材へ保存されるのが一番重い事故）。検証結果は入力欄が編集を続けるかの判断に使う
    const handleUpdateData = useCallback((rowId: string, columnId: string, value: unknown): CoerceResult & { rowId?: string } => {
        const rowData = data.find(r => r.id === rowId);
        if (!rowData) {
            const reason = 'この行は表示されなくなったため保存していません';
            toast.error(reason);
            return { ok: false, reason };
        }

        const coerced = coerceCellValue(columnId, value);
        if (!coerced.ok) {
            toast.error(coerced.reason);
            return coerced;
        }
        void applyRowUpdates(rowData, { [columnId]: coerced.value });
        // 代表行の名称の確定で行が作り直される。入力欄が移動先を引き直すために新しい id を返す
        return rowData._isGroup && columnId === 'name'
            ? { ...coerced, rowId: groupRowId(rowData.type, coerced.value) }
            : coerced;
    }, [data, applyRowUpdates]);

    // 表インスタンスは columns の後に作られるので、貼り付けハンドラからは ref 経由で読む
    // （columns → handlePasteMatrix → table の循環を避けるため）
    const tableRef = useRef<Table<RowMember> | null>(null);

    /**
     * 複数セル貼り付け（2026-08-03 段階4-7）
     *
     * 旧実装は起点セルから DOM を辿って値を配っていたため、仮想化テーブルで
     * 画面に描かれていない行が無言で捨てられていた（50行貼って十数行）。
     * ここでは表の **行データ**（並べ替え後の順序）に対して当てるので、
     * スクロール位置や描画状態に左右されない。
     *
     * 入らなかったぶんは必ず理由つきで知らせる。表の行数を超えた分を黙って
     * 捨てると「全部入った」と誤認したまま提出まで進む。
     */
    const handlePasteMatrix = useCallback(async (
        anchor: { rowId: string; columnId: string },
        matrix: string[][],
    ) => {
        const tableInstance = tableRef.current;
        if (!tableInstance) return;

        const visualRows = tableInstance.getRowModel().rows;
        const startRow = visualRows.findIndex(r => r.id === anchor.rowId);
        const startCol = PASTE_COLUMN_ORDER.indexOf(
            anchor.columnId as typeof PASTE_COLUMN_ORDER[number]
        );
        if (startRow < 0 || startCol < 0) {
            toast.error('この列には貼り付けできません');
            return;
        }

        let applied = 0;
        let rowsBeyondTable = 0;
        let cellsBeyondTable = 0;
        let lockedRows = 0;
        const rejected: string[] = [];
        // S8: 超過行は捨てずに「新しい部材」候補として集める。
        // 作れるのは name 列を含む貼り付け（startCol===0）のみ＝名無しの部材を作らない。
        // 寸法の欠けた候補行は黙って0にせず理由つきで弾く（数量を推測で動かさない）
        const newRowCandidates: Record<string, unknown>[] = [];

        const pending: Array<{ rowData: RowMember; updates: Record<string, unknown> }> = [];
        matrix.forEach((cells, dr) => {
            const target = visualRows[startRow + dr];
            if (!target) {
                if (startCol !== 0) {
                    rowsBeyondTable++;
                    return;
                }
                const candidate: Record<string, unknown> = {};
                let bad = false;
                cells.forEach((cellText, dc) => {
                    const columnId = PASTE_COLUMN_ORDER[startCol + dc];
                    if (!columnId || cellText === '') return;
                    const coerced = coerceCellValue(columnId, cellText);
                    if (!coerced.ok) {
                        rejected.push(`${dr + 1}行目(新規): ${coerced.reason}`);
                        bad = true;
                        return;
                    }
                    candidate[columnId] = coerced.value;
                });
                if (bad) return;
                const name = String(candidate.name ?? '').trim();
                if (!name) {
                    rejected.push(`${dr + 1}行目(新規): 名称が空のため部材を作れません`);
                    return;
                }
                const missing = ['width', 'depth', 'height']
                    .filter(k => candidate[k] === undefined)
                    .map(k => COLUMN_LABELS_JA[k]);
                if (missing.length > 0) {
                    rejected.push(
                        `${dr + 1}行目(新規): ${missing.join('・')}が無いため部材を作れません`
                        + `（寸法なしの部材は数量に入らないため作りません）`);
                    return;
                }
                newRowCandidates.push({ ...candidate, name });
                return;
            }
            const rowData = target.original;
            if (rowData.is_locked || rowData.is_deleted) {
                lockedRows++;
                return;
            }
            // 1行ぶんをまとめてから1回で反映する。セルごとに反映すると
            // 50行×7列の貼り付けで PUT が 350 本飛ぶ（1行1本なら 50 本）
            const rowUpdates: Record<string, unknown> = {};
            cells.forEach((cellText, dc) => {
                const columnId = PASTE_COLUMN_ORDER[startCol + dc];
                if (!columnId) {
                    cellsBeyondTable++;
                    return;
                }
                if (cellText === '') return;  // 空欄は「変更しない」
                const coerced = coerceCellValue(columnId, cellText);
                if (!coerced.ok) {
                    rejected.push(`${dr + 1}行目: ${coerced.reason}`);
                    return;
                }
                rowUpdates[columnId] = coerced.value;
                applied++;
            });
            if (Object.keys(rowUpdates).length > 0) {
                pending.push({ rowData, updates: rowUpdates });
            }
        });

        // 貼り付け全体を 1 回の要求で保存する。全部か無か、取り消しは 1 段。
        // グループの代表行は同名・同種別の全部材へ広げる
        if (pending.length > 0) {
            const members = useProjectStore.getState().currentProject?.floors
                .find(f => f.id === useProjectStore.getState().currentFloorId)?.members ?? [];
            const items = pending.flatMap(({ rowData, updates }) => (rowData._isGroup
                ? members
                    .filter(m => m.type === rowData.type && m.name === rowData.name)
                    .map(m => ({ memberId: m.id, updates }))
                : [{ memberId: rowData.id, updates }]));
            const result = await updateMembersBatch(items, { label: '貼り付け' });
            // 成功の通知は結果を見てから。失敗の理由はストアが通知する
            if (result.conflict) {
                toast.warning(`貼り付けた ${applied} セルはまだ保存していません。他の人の変更と重なったので、確認画面で選んでください`);
            } else if (!result.ok) {
                toast.warning(`貼り付けた ${applied} セルは保存していません（理由は別の通知を確認してください）`);
            } else if (result.updated > 0) {
                toast.success(`${applied} セルに貼り付けました（取り消しは Ctrl+Z 一回で戻せます）`);
            } else {
                toast.info('貼り付けた値は今の値と同じです。変更はありません');
            }
        }

        // S8: 超過行の候補があれば確認パネルを開く（勝手には作らない・種別は人が選ぶ）
        if (newRowCandidates.length > 0) {
            setPendingNewRows(newRowCandidates);
        }

        const problems: string[] = [];
        if (rowsBeyondTable > 0) {
            problems.push(
                `${rowsBeyondTable} 行は表の行数を超えたため取り込んでいません`
                + `（新しい部材として追加するには名称列を含めて貼り付けてください）`
            );
        }
        if (cellsBeyondTable > 0) {
            problems.push(`${cellsBeyondTable} セルは表の列数を超えたため取り込んでいません`);
        }
        if (lockedRows > 0) {
            problems.push(`${lockedRows} 行はロック中／削除済みのため変更していません`);
        }
        if (rejected.length > 0) {
            const head = rejected.slice(0, 3).join(' / ');
            problems.push(
                `${rejected.length} セルは値が不正のため取り込んでいません: ${head}`
                + (rejected.length > 3 ? ' ほか' : '')
            );
        }
        if (problems.length > 0) {
            toast.error(problems.join('\n'));
        } else if (applied === 0) {
            toast.info('貼り付ける値がありませんでした');
        }
    }, [updateMembersBatch]);

    // 列定義は一度だけ作る。部材が変わるたびに作り直すと cell 関数の同一性が変わり、
    // 表の全セルが作り直されて編集中の入力とフォーカスが消える（保存のたびに起きていた）。
    // そのため **cell の中で画面の値を直接読まない**。必ず cellApi 経由で最新を読む。
    const memberIndexById = useMemo(() => new Map(rawData.map((m, i) => [m.id, i])), [rawData]);
    const cellApi = useRef({ handleUpdateData, handlePasteMatrix, memberIndexById, confidenceThreshold });
    cellApi.current = { handleUpdateData, handlePasteMatrix, memberIndexById, confidenceThreshold };

    const columns = useMemo(() => {
        const updateData = (rowId: string, columnId: string, value: unknown) =>
            cellApi.current.handleUpdateData(rowId, columnId, value);
        const onPasteMatrix: React.ComponentProps<typeof EditableCell>['onPasteMatrix'] = (anchor, matrix) => {
            void cellApi.current.handlePasteMatrix(anchor, matrix);
        };
        return [
        columnHelper.accessor('pickup_order', {
            header: '#',
            size: 50,
            cell: info => {
                const row = info.row.original;
                return (
                    <div className={`text-center font-mono ${row.is_anchor ? 'text-yellow-400 font-bold' : 'text-gray-400'}`}>
                        {row.is_anchor ? '★' : ''}{info.getValue() ?? '-'}
                    </div>
                );
            },
        }),
        columnHelper.accessor(row => {
            const prefix = (row.type || 'OTH').charAt(0).toUpperCase();
            const index = (cellApi.current.memberIndexById.get(row.id) ?? -1) + 1;
            return `${prefix}-${index.toString().padStart(3, '0')}`;
        }, {
            id: 'display_code',
            header: 'コード',
            size: 80,
            cell: info => <div className="font-mono text-blue-400">{info.getValue()}</div>,
        }),
        columnHelper.accessor('name', {
            header: '名称',
            size: 150,
            cell: info => (
                <div className="text-left pl-4 font-medium flex items-center justify-between">
                    <EditableCell
                        value={info.getValue()}
                        row={info.row}
                        column={info.column}
                        table={info.table}
                        updateData={updateData}
                        onPasteMatrix={onPasteMatrix}
                        editable={!info.row.original.is_locked && !info.row.original.is_deleted}
                    />
                    {info.row.original._isGroup && (
                        <span className="text-xs bg-zinc-700 text-zinc-300 px-1.5 rounded ml-2">
                            x{info.row.original._count}
                        </span>
                    )}
                </div>
            ),
        }),
        columnHelper.accessor('type', {
            header: '種別',
            size: 80,
            cell: info => <div className="text-center">{info.getValue()}</div>,
        }),
        columnHelper.accessor('width', {
            header: '幅 (m)',
            size: 80,
            cell: info => (
                <div className="text-right pr-4">
                    <EditableCell
                        value={dimensionOrEmpty(info.row.original, 'width', info.getValue())}
                        row={info.row}
                        column={info.column}
                        table={info.table}
                        updateData={updateData}
                        onPasteMatrix={onPasteMatrix}
                        type="number"
                        placeholder="未入力"
                        editable={!info.row.original.is_locked && !info.row.original.is_deleted}
                    />
                </div>
            ),
        }),
        columnHelper.accessor('depth', {
            header: '奥 (m)',
            size: 80,
            cell: info => (
                <div className="text-right pr-4">
                    <EditableCell
                        value={dimensionOrEmpty(info.row.original, 'depth', info.getValue())}
                        row={info.row}
                        column={info.column}
                        table={info.table}
                        updateData={updateData}
                        onPasteMatrix={onPasteMatrix}
                        type="number"
                        placeholder="未入力"
                        editable={!info.row.original.is_locked && !info.row.original.is_deleted}
                    />
                </div>
            ),
        }),
        columnHelper.accessor('height', {
            header: '高 (m)',
            size: 80,
            cell: info => (
                <div className="text-right pr-4">
                    <EditableCell
                        value={dimensionOrEmpty(info.row.original, 'height', info.getValue())}
                        row={info.row}
                        column={info.column}
                        table={info.table}
                        updateData={updateData}
                        onPasteMatrix={onPasteMatrix}
                        type="number"
                        placeholder="未入力"
                        editable={!info.row.original.is_locked && !info.row.original.is_deleted}
                    />
                </div>
            ),
        }),
        columnHelper.accessor('pos_x', {
            header: 'X (m)',
            size: 90,
            cell: info => {
                if (info.row.original._isGroup) return <div className="text-center text-zinc-500">-</div>;
                return (
                    <div className="text-right pr-4 text-zinc-400">
                        <EditableCell
                            value={metersOrEmpty(info.getValue())}
                            row={info.row}
                            column={info.column}
                            table={info.table}
                            updateData={updateData}
                            onPasteMatrix={onPasteMatrix}
                            type="number"
                            placeholder="未入力"
                            editable={!info.row.original.is_locked && !info.row.original.is_deleted}
                        />
                    </div>
                );
            },
        }),
        columnHelper.accessor('pos_y', {
            header: 'Y (m)',
            size: 90,
            cell: info => {
                if (info.row.original._isGroup) return <div className="text-center text-zinc-500">-</div>;
                return (
                    <div className="text-right pr-4 text-zinc-400">
                        <EditableCell
                            value={metersOrEmpty(info.getValue())}
                            row={info.row}
                            column={info.column}
                            table={info.table}
                            updateData={updateData}
                            onPasteMatrix={onPasteMatrix}
                            type="number"
                            placeholder="未入力"
                            editable={!info.row.original.is_locked && !info.row.original.is_deleted}
                        />
                    </div>
                );
            },
        }),
        columnHelper.accessor('pos_z', {
            header: 'Z (m)',
            size: 80,
            cell: info => {
                if (info.row.original._isGroup) return <div className="text-center text-zinc-500">-</div>;
                return (
                    <div className="text-right pr-4 text-zinc-400">
                        <EditableCell
                            value={metersOrEmpty(info.getValue())}
                            row={info.row}
                            column={info.column}
                            table={info.table}
                            updateData={updateData}
                            onPasteMatrix={onPasteMatrix}
                            type="number"
                            placeholder="未入力"
                            editable={!info.row.original.is_locked && !info.row.original.is_deleted}
                        />
                    </div>
                );
            },
        }),
        columnHelper.accessor('formwork_type', {
            header: '仕上げ',
            size: 80,
            cell: info => {
                const row = info.row.original;
                const value: FormworkType = (info.getValue() as FormworkType | undefined) ?? 'NORMAL';
                const isDisabled = !!row.is_locked || !!row.is_deleted;
                return (
                    <select
                        value={value}
                        disabled={isDisabled}
                        onChange={(e) => updateData(info.row.id, 'formwork_type', e.target.value)}
                        title="型枠区分（普通/打放）"
                        className={`w-full bg-transparent text-center text-sm border-0 focus:outline-none focus:ring-1 focus:ring-blue-500 rounded
                            ${isDisabled ? 'cursor-not-allowed opacity-50' : 'cursor-pointer hover:bg-zinc-800'}`}
                    >
                        {FORMWORK_TYPE_OPTIONS.map((opt) => (
                            <option key={opt.value} value={opt.value}>{opt.label}</option>
                        ))}
                    </select>
                );
            },
        }),
        columnHelper.accessor('location_type', {
            header: '部位',
            size: 80,
            cell: info => {
                const row = info.row.original;
                const value: LocationType = (info.getValue() as LocationType | undefined) ?? 'ABOVE_GROUND';
                const isDisabled = !!row.is_locked || !!row.is_deleted;
                return (
                    <select
                        value={value}
                        disabled={isDisabled}
                        onChange={(e) => updateData(info.row.id, 'location_type', e.target.value)}
                        title="部位区分（基礎/地上/設備）"
                        className={`w-full bg-transparent text-center text-sm border-0 focus:outline-none focus:ring-1 focus:ring-blue-500 rounded
                            ${isDisabled ? 'cursor-not-allowed opacity-50' : 'cursor-pointer hover:bg-zinc-800'}`}
                    >
                        {LOCATION_TYPE_OPTIONS.map((opt) => (
                            <option key={opt.value} value={opt.value}>{opt.label}</option>
                        ))}
                    </select>
                );
            },
        }),
        columnHelper.accessor(m => {
            // バックエンドのハイブリッド読込（calculation_service.py / HYBRID_B_TYPES）と
            // 同一ロジックで表示する。画面の行の数字＝合計・内訳書の数字、を崩さない
            const mode = useProjectStore.getState().calculationMode;
            if (m.is_locked) return m.formwork_area;             // 人間確定値
            if (mode !== 'standard') return m.formwork_area;
            return HYBRID_B_TYPES.has(m.type)
                ? (m.formwork_area_sfcgal ?? m.formwork_area)    // 幾何(B)優先
                : m.formwork_area;                                // 積算式(A): 特殊型枠・形状特異型
        }, {
            id: 'formwork_area_display',
            header: () => <AreaHeader />,
            // 「変更前の値」を添えても見出しが切れない幅
            size: 180,
            cell: info => <AreaCell value={info.getValue()} member={info.row.original} />,
        }),
        columnHelper.accessor('needs_review', {
            header: '⚠',
            size: 60,
            cell: info => {
                const m = info.row.original;
                if (m.needs_review) {
                    return (
                        <div className="text-center cursor-help" title={m.review_reason || '要確認'}>
                            ⚠️
                        </div>
                    );
                }
                const conf = m.confidence_score ?? m.confidence;
                if (needsInputReview(m, cellApi.current.confidenceThreshold)) {
                    return (
                        <div
                            className="text-center text-amber-400 text-xs cursor-help"
                            title={`入力確認が必要です${conf == null ? '' : `（AI確信度 ${(conf * 100).toFixed(0)}%）`}`}
                        >
                            未確認
                        </div>
                    );
                }
                return null;
            },
        }),
        columnHelper.accessor('is_locked', {
            header: '🔒',
            size: 50,
            cell: info => <div className="text-center">{info.getValue() ? <span title="ロック中（人間確定値・再計算で上書きされません）">🔒</span> : ''}</div>,
        }),
        ];
    }, []);

    const [sorting, setSorting] = React.useState<SortingState>([
        { id: 'type', desc: false },
        { id: 'name', desc: false },
    ]);

    const table = useReactTable({
        data,
        columns,
        state: { sorting },
        onSortingChange: setSorting,
        getCoreRowModel: getCoreRowModel(),
        getSortedRowModel: getSortedRowModel(),
        getRowId: row => row.id,
    });
    // 貼り付けハンドラが並べ替え後の行順を読むための参照（render 中に差し替える）
    tableRef.current = table;

    const currentFloor = currentProject?.floors.find(f => f.id === currentFloorId);
    const isProjectApproved = (currentProject?.settings as Record<string, unknown> | undefined)?.status === 'approved';
    const floorIsEmpty = !!currentFloor && currentFloor.members.length === 0;
    // 高さが必要なのに未入力の部材。判定はサーバーの input_status に任せる（種別ごとの要否を二重に持たない）
    const missingHeightGroups = useMemo(() => {
        const groups = new Map<string, string[]>();
        for (const member of currentFloor?.members ?? []) {
            if (member.is_locked || member.is_deleted) continue;
            if (!member.input_status?.missing_fields?.includes('height')) continue;
            groups.set(member.type, [...(groups.get(member.type) ?? []), member.id]);
        }
        return Array.from(groups, ([type, ids]) => ({
            type, ids, label: MEMBER_TYPE_OPTIONS.find(option => option.value === type)?.label ?? type,
        }));
    }, [currentFloor]);
    const missingHeightCount = missingHeightGroups.reduce((sum, group) => sum + group.ids.length, 0);

    const createPendingRows = async () => {
        if (!pendingNewRows || !currentFloorId || !currentProject) return;
        setCreatingNewRows(true);
        try {
            const { membersApi } = await import('@/services/api');
            await membersApi.bulkCreateMembers(
                currentFloorId,
                pendingNewRows.map(r => ({
                    type: pendingNewType,
                    pos_x: 0, pos_y: 0, pos_z: 0,
                    ...r,
                })));
            await fetchProject(currentProject.id);
            toast.success(`${pendingNewRows.length} 件を部材として追加しました`);
            setPendingNewRows(null);
        } catch (e) {
            // 全件拒否＝サーバが何件目が範囲外かを名指しで返す。そのまま見せる
            notifyApiError(e, { fallback: '部材の一括追加に失敗しました' });
        } finally {
            setCreatingNewRows(false);
        }
    };

    return (
        <div className="spreadsheet-panel" role="region" aria-label="部材一覧スプレッドシート">
            {/* S8: 貼り付けが表の行数を超えたとき、超過分を新しい部材として追加する確認。
                勝手に作らない（種別は貼り付けデータに無い＝人が決める） */}
            {pendingNewRows && (
                <div className="flex items-center gap-3 px-3 py-2 bg-amber-950/40 border-b border-amber-700 text-xs"
                    role="alertdialog" aria-label="貼り付け超過行の部材追加確認">
                    <span className="text-amber-200 font-bold">
                        表を超えた {pendingNewRows.length} 行を新しい部材として追加できます
                        （{pendingNewRows.slice(0, 3).map(r => String(r.name)).join('・')}
                        {pendingNewRows.length > 3 ? ' ほか' : ''}）
                    </span>
                    <label className="flex items-center gap-1 text-amber-100">
                        種別:
                        <select
                            value={pendingNewType}
                            onChange={e => setPendingNewType(e.target.value)}
                            className="bg-zinc-800 border border-zinc-600 rounded px-1 py-0.5">
                            {MEMBER_TYPE_OPTIONS.map(option => (
                                <option key={option.value} value={option.value}>{option.label}</option>
                            ))}
                        </select>
                    </label>
                    <button
                        onClick={createPendingRows}
                        disabled={creatingNewRows}
                        className="px-3 py-1 bg-amber-600 hover:bg-amber-500 disabled:opacity-50 text-white rounded font-bold">
                        {creatingNewRows ? '追加中…' : '追加する'}
                    </button>
                    <button
                        onClick={() => setPendingNewRows(null)}
                        disabled={creatingNewRows}
                        className="px-3 py-1 bg-zinc-700 hover:bg-zinc-600 text-gray-200 rounded">
                        取り込まない
                    </button>
                </div>
            )}
            <div className={`spreadsheet-header ${toolbarStyles.toolbar} ${toolbarStyles.header}`} role="group" aria-label="部材一覧の操作">
                <div className={`flex items-center ${toolbarStyles.navigation}`}>
                    {/* 部材一覧 ⇔ 内訳書 の切替（3-3 視覚トレーサビリティ）。
                        同じ下部パネル内で切り替えることで 1 画面内に収める */}
                    <div className="flex items-center gap-1 bg-zinc-800 p-0.5 rounded" role="tablist">
                        <button
                            role="tab"
                            aria-selected={activeTab === 'members'}
                            onClick={() => setActiveTab('members')}
                            className={`px-3 py-1 rounded text-xs transition-colors ${activeTab === 'members'
                                ? 'bg-accent text-white font-bold' : 'text-zinc-400 hover:text-zinc-200'}`}
                        >
                            部材一覧 ({data.length})
                        </button>
                        <button
                            role="tab"
                            aria-selected={activeTab === 'breakdown'}
                            onClick={() => setActiveTab('breakdown')}
                            title="出力する内訳書と同じ行を表示し、行から部材を辿れます"
                            className={`px-3 py-1 rounded text-xs transition-colors ${activeTab === 'breakdown'
                                ? 'bg-accent text-white font-bold' : 'text-zinc-400 hover:text-zinc-200'}`}
                        >
                            {/* 2026-08-11 UX検査: 同じ画面に「内訳書」が2つ（この表示タブと
                                Excel出力ボタン）あり、目的が「内訳書Excel」の人が
                                どちらを押すか決められなかった。用途で言い切る */}
                            📑 内訳書を見る
                        </button>
                        <button role="tab" aria-selected={activeTab === 'bottom'}
                            onClick={() => setActiveTab('bottom')}
                            className={`px-3 py-1 rounded text-xs transition-colors ${activeTab === 'bottom'
                                ? 'bg-accent text-white font-bold' : 'text-zinc-400 hover:text-zinc-200'}`}>
                            底受け
                        </button>
                    </div>
                    {/* 表を画面いっぱいに広げる（2026-08-12 UX検査）。
                        実案件は 49〜785 部材あり、下部の帯では3〜4行しか見えず
                        Excel と紙に慣れた利用者の検算に耐えなかった。
                        図面は隠すだけ（アンマウントしない）ので、戻れば元の表示位置に戻る */}
                    <button
                        onClick={() => setTableFocused(!isTableFocused)}
                        title={isTableFocused
                            ? '図面（2D/3D）をもう一度表示します'
                            : '図面を隠して、表を画面いっぱいに広げます'}
                        aria-pressed={isTableFocused}
                        className={`px-3 py-1 rounded text-xs font-bold transition-colors border whitespace-nowrap ${isTableFocused
                            ? 'bg-blue-600 hover:bg-blue-500 text-white border-blue-500'
                            : 'bg-zinc-800 hover:bg-zinc-700 text-zinc-200 border-zinc-600'}`}
                    >
                        {isTableFocused ? '🖼 図面に戻る' : '⛶ 表を広げる'}
                    </button>
                    {/* 選択の有無でツールバーの段数を変えない。1 回目のクリックで表がずれると
                        2 回目が別の行に当たり、別の部材へ保存される（2026-11-06 に実測で確認）。
                        幅も件数の桁で変わらないように最小幅を取る */}
                    <span className={`text-blue-400 font-bold min-w-[5.5rem] ${selectedMemberIds.length === 0 ? 'invisible' : ''}`}>
                        {selectedMemberIds.length} 件選択中
                    </span>
                    {activeTab === 'members' && showSelectedOnly && (
                        <button
                            onClick={() => setShowSelectedOnly(false)}
                            className="px-2 py-0.5 text-xs bg-blue-900/60 hover:bg-blue-800 text-blue-200 rounded"
                            title="内訳書の行で絞り込み中。クリックで解除"
                        >
                            内訳書の行で絞込中 ✕
                        </button>
                    )}
                </div>
                <div className={`flex items-center ${toolbarStyles.filters} ${activeTab !== 'members' ? 'hidden' : ''}`}>
                    {/* フィルタ検索 */}
                    <input
                        type="text"
                        placeholder="名称で検索..."
                        aria-label="部材名称で検索"
                        value={filterText}
                        onChange={(e) => setFilterText(e.target.value)}
                        className="px-2 py-1 text-xs bg-zinc-800 border border-zinc-600 rounded w-32 focus:border-blue-500 focus:outline-none"
                    />
                    {/* 種別フィルタ */}
                    <select
                        value={filterType}
                        onChange={(e) => setFilterType(e.target.value)}
                        aria-label="種別でフィルタ"
                        title="種別でフィルタ"
                        className="px-2 py-1 text-xs bg-zinc-800 border border-zinc-600 rounded focus:border-blue-500 focus:outline-none"
                    >
                        <option value="">全種別</option>
                        {memberTypes.map(t => (
                            <option key={t} value={t}>{t}</option>
                        ))}
                    </select>
                    {/* 型枠区分フィルタ (S1-2) */}
                    <select
                        value={filterFormworkType}
                        onChange={(e) => setFilterFormworkType(e.target.value)}
                        aria-label="仕上げでフィルタ"
                        title="仕上げでフィルタ"
                        className="px-2 py-1 text-xs bg-zinc-800 border border-zinc-600 rounded focus:border-blue-500 focus:outline-none"
                    >
                        <option value="">全仕上げ</option>
                        {FORMWORK_TYPE_OPTIONS.map(opt => (
                            <option key={opt.value} value={opt.value}>{opt.label}</option>
                        ))}
                    </select>
                    <select
                        value={filterLocationType}
                        onChange={(e) => setFilterLocationType(e.target.value)}
                        aria-label="部位でフィルタ"
                        title="部位でフィルタ"
                        className="px-2 py-1 text-xs bg-zinc-800 border border-zinc-600 rounded focus:border-blue-500 focus:outline-none"
                    >
                        <option value="">全部位</option>
                        {LOCATION_TYPE_OPTIONS.map(opt => (
                            <option key={opt.value} value={opt.value}>{opt.label}</option>
                        ))}
                    </select>
                    {/* 一括編集ボタン (S1-2) */}
                    <button
                        onClick={() => setShowBulkEdit(true)}
                        disabled={selectedMemberIds.length === 0}
                        aria-label={`選択中の${selectedMemberIds.length}件を一括編集`}
                        className="px-3 py-1 text-xs bg-blue-900/50 hover:bg-blue-800 text-blue-200 rounded flex items-center justify-center gap-1 min-w-[7.5rem] disabled:opacity-50 disabled:cursor-not-allowed"
                    >
                        {selectedMemberIds.length > 0 ? `✏️ ${selectedMemberIds.length}件一括編集` : '✏️ 一括編集'}
                    </button>
                    {/* 一括承認ボタン (S1-1) */}
                    <button
                        onClick={handleBulkConfirm}
                        disabled={isConfirming || selectedMemberIds.length === 0}
                        aria-label={`選択中の${selectedMemberIds.length}件の入力を確認`}
                        title="採用根拠と照合チェックが保存済みの部材を確認する。不足する部材は対象外です"
                        className="px-3 py-1 text-xs bg-emerald-900/50 hover:bg-emerald-800 text-emerald-200 rounded flex items-center justify-center gap-1 min-w-[7.5rem] disabled:opacity-50 disabled:cursor-not-allowed"
                    >
                        {isConfirming ? '確認中...' : selectedMemberIds.length > 0 ? `✅ ${selectedMemberIds.length}件入力確認` : '✅ 入力確認'}
                    </button>
                    {/* 一括削除ボタン */}
                    <button
                        onClick={handleBulkDelete}
                        disabled={isDeleting || selectedMemberIds.length === 0}
                        aria-label={`選択中の${selectedMemberIds.length}件を削除`}
                        className="px-3 py-1 text-xs bg-red-900/50 hover:bg-red-800 text-red-200 rounded flex items-center justify-center gap-1 min-w-[6rem] disabled:opacity-50 disabled:cursor-not-allowed"
                    >
                        {isDeleting ? '削除中...' : selectedMemberIds.length > 0 ? `🗑️ ${selectedMemberIds.length}件削除` : '🗑️ 削除'}
                    </button>
                    {/* 全選択/解除 */}
                    <button
                        onClick={() => handleSelectAll(selectedMemberIds.length === 0)}
                        aria-label={selectedMemberIds.length > 0 ? '選択を全て解除' : '全て選択'}
                        className="px-2 py-1 text-xs bg-zinc-700 hover:bg-zinc-600 rounded min-w-[4.5rem]"
                    >
                        {selectedMemberIds.length > 0 ? '選択解除' : '全選択'}
                    </button>
                    <label className="text-xs flex items-center gap-2 cursor-pointer select-none">
                        <input
                            type="checkbox"
                            checked={isGroupMode}
                            onChange={(e) => setIsGroupMode(e.target.checked)}
                            className="bg-zinc-800 border-zinc-600 rounded"
                        />
                        <span className={isGroupMode ? "text-accent font-bold" : "text-gray-400"}>
                            名前でグループ化
                        </span>
                    </label>
                    {/* Phase 9: AI検査官モード */}
                    <div className="flex items-center gap-2 border-l border-zinc-600 pl-3 ml-2">
                        <label className="text-xs flex items-center gap-2 cursor-pointer select-none">
                            <input
                                type="checkbox"
                                checked={isAiReviewMode}
                                onChange={(e) => setAiReviewMode(e.target.checked)}
                                className="bg-zinc-800 border-zinc-600 rounded"
                            />
                            <span className={isAiReviewMode ? "text-orange-400 font-bold" : "text-gray-400"}>
                                🔍 確認が必要
                            </span>
                        </label>
                        {isAiReviewMode && (
                            <div className="flex items-center gap-1">
                                <label htmlFor="confidence-threshold" className="text-xs text-gray-500">旧読取の確信度</label>
                                <input
                                    id="confidence-threshold"
                                    type="range"
                                    min="0.1"
                                    max="1.0"
                                    step="0.1"
                                    title="確信度しきい値"
                                    value={confidenceThreshold}
                                    onChange={(e) => setConfidenceThreshold(parseFloat(e.target.value))}
                                    className="w-20 h-1"
                                />
                                <span className="text-xs text-orange-400 font-mono">&lt;{confidenceThreshold.toFixed(1)}</span>
                            </div>
                        )}
                    </div>
                </div>
            </div>

            {/* Calculation Controls & Summary */}
            <CalculationSummaryPanel />

            {/* S1-2: 一括編集モーダル */}
            {showBulkEdit && (
                <BulkEditModal
                    selectedCount={selectedMemberIds.length}
                    hint={bulkEditHint}
                    projectId={currentProject?.id}
                    onApply={async (updates) => {
                        const ids = [...selectedMemberIds];
                        setShowBulkEdit(false);
                        setBulkEditHint(null);

                        // 寸法も区分も 1 回の要求でまとめて保存する。全部か無か。
                        // bottom_face_policy は null（指定解除）が有効値なのでキーの有無で判定する
                        const hasBottomPolicy = 'bottom_face_policy' in updates;
                        const hasClassification = 'formwork_type' in updates || 'location_type' in updates;
                        // 面ごとの区分も null（指定なしへ戻す）が有効値なので、キーの有無で判定する
                        const hasFaceClass = 'side_class' in updates || 'bottom_class' in updates;
                        const hasDimensions = ['width', 'depth', 'height'].some(key => key in updates);
                        const result = await updateMembersBatch(
                            ids.map(memberId => ({ memberId, updates })),
                            { label: '一括編集' },
                        );
                        if (result.conflict) {
                            toast.warning('まだ保存していません。他の人の変更と重なったので、確認画面で選んでください');
                            return;
                        }
                        if (!result.ok) {
                            toast.warning(`${ids.length}件とも保存していません（理由は別の通知を確認してください）`);
                            return;
                        }
                        if (result.updated > 0) {
                            const what = [
                                hasDimensions && '寸法', hasClassification && '型枠区分',
                                hasFaceClass && '側面・底面の区分', hasBottomPolicy && '底面型枠の扱い',
                            ].filter(Boolean).join('・');
                            toast.success(`${result.updated}件の${what}を更新しました`
                                + (hasBottomPolicy ? ' / 数量への反映は次回の積算実行から' : ''));
                        } else if (result.skipped === 0) {
                            toast.info('今の値と同じです。変更はありません');
                        }
                        clearSelection();
                    }}
                    onClose={() => { setShowBulkEdit(false); setBulkEditHint(null); }}
                />
            )}

            {/* 表と、表を広げている間のプロパティ欄。帯の下だけで幅を分ける */}
            <div className="flex-1 min-h-0 flex">
                <div className="flex-1 min-w-0 flex flex-col">
                    {/* Table (Header + Virtualized Body) */}
                    {activeTab === 'members' && floorIsEmpty && !isProjectApproved && currentProject && currentFloorId ? (
                        <EmptyFloorPaste
                            // 空の階どうしの切替でも作り直す。前の階の本文が切替先へ追加されないように
                            key={currentFloorId}
                            floorId={currentFloorId}
                            floorName={currentFloor?.name}
                            columns={PASTE_COLUMN_ORDER}
                            coerce={coerceCellValue}
                            onCreated={() => fetchProject(currentProject.id)}
                        />
                    ) : activeTab === 'members' ? (
                        <SpreadsheetTable
                            table={table}
                            data={data}
                            selectedMemberIds={selectedMemberIds}
                            selectMember={selectMember}
                            isGroupMode={isGroupMode}
                        />
                    ) : activeTab === 'bottom' ? (
                        <BottomFormworkPanel />
                    ) : (
                        <BreakdownPanel
                            onInspectMembers={(memberIds) => {
                                // 内訳書の行 → その部材だけを表で確認する。
                                // 他のフィルタが効いたままだと「行の部材が出てこない」ため同時に解除する
                                setFilterText('');
                                setFilterType('');
                                setFilterFormworkType('');
                                setFilterLocationType('');
                                setAiReviewMode(false);
                                setIsGroupMode(false);
                                setBreakdownMemberIds(memberIds);
                                setShowSelectedOnly(true);
                                setActiveTab('members');
                            }}
                        />
                    )}
                    {/* 表の下に 1 行で置く。上に置くと、入れ終えて消えた時に行がずれて次のクリックが別の行に当たる。
                        折り返すと 1366 幅で表の行が見えなくなる */}
                    {activeTab === 'members' && missingHeightCount > 0 && !isProjectApproved && (
                        <div role="status" aria-label="高さが未入力の部材"
                            className="shrink-0 flex items-center gap-2 px-3 py-0.5 border-t border-amber-700 bg-amber-950/40 text-xs whitespace-nowrap overflow-x-auto">
                            <span className="text-amber-200 font-bold">
                                高さが未入力の部材 {missingHeightCount} 件（数量に入りません）
                            </span>
                            <span className="text-amber-300">まとめて指定:</span>
                            {missingHeightGroups.map(group => (
                                <button key={group.type} type="button"
                                    aria-label={`${group.label} ${group.ids.length} 件の高さをまとめて指定`}
                                    title={`${group.label} ${group.ids.length} 件の高さをまとめて指定`}
                                    onClick={() => {
                                        setSelection(group.ids);
                                        setBulkEditHint(`${group.label} ${group.ids.length} 件の高さをまとめて指定します。`
                                            + '図面に無い値なので既定値は入りません。入力した値を保存します。');
                                        setShowBulkEdit(true);
                                    }}
                                    className="px-2 bg-amber-700 hover:bg-amber-600 text-white rounded">
                                    {group.label} {group.ids.length} 件
                                </button>
                            ))}
                        </div>
                    )}
                </div>
                {sidePanel}
            </div>
        </div>
    );
};
