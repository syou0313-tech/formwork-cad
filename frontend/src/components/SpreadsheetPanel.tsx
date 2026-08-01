'use client';

import React, { useMemo, useCallback } from 'react';
import {
    useReactTable,
    getCoreRowModel,
    getSortedRowModel,
    createColumnHelper,
    SortingState,
} from '@tanstack/react-table';
import { toast } from 'sonner';
import { useProjectStore, Member, FormworkType, LocationType } from '@/store/useProjectStore';
import { HYBRID_B_TYPES } from '@/constants/calculation';
import { EditableCell } from './EditableCell';
import { membersApi } from '@/services/api';
import { CalculationSummaryPanel } from './spreadsheet/CalculationSummaryPanel';
import { SpreadsheetTable } from './spreadsheet/SpreadsheetTable';
import { BulkEditModal } from './spreadsheet/BulkEditModal';
import { BreakdownPanel } from './spreadsheet/BreakdownPanel';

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

export const SpreadsheetPanel = () => {
    const [isGroupMode, setIsGroupMode] = React.useState(false);
    const [filterText, setFilterText] = React.useState('');
    const [filterType, setFilterType] = React.useState<string>('');
    const [isDeleting, setIsDeleting] = React.useState(false);
    const [isConfirming, setIsConfirming] = React.useState(false);
    const [showBulkEdit, setShowBulkEdit] = React.useState(false);
    const [filterFormworkType, setFilterFormworkType] = React.useState<string>('');
    const [filterLocationType, setFilterLocationType] = React.useState<string>('');
    // 3-3 視覚トレーサビリティ: 内訳書タブと、内訳書の行から辿ってきた絞り込み
    const [activeTab, setActiveTab] = React.useState<'members' | 'breakdown'>('members');
    const [showSelectedOnly, setShowSelectedOnly] = React.useState(false);
    const [breakdownMemberIds, setBreakdownMemberIds] = React.useState<string[]>([]);

    const {
        currentProject,
        currentFloorId,
        selectedMemberIds,
        selectMember,
        clearSelection,
        updateMember,
        updateMembersBy,
        fetchProject,
        // S1-1: AI Vision 確信度レビュー（store 経由・AIVisionImportPanel と共有）
        isAiReviewMode,
        confidenceThreshold,
        setAiReviewMode,
        setConfidenceThreshold,
        bulkConfirmMembers,
        bulkUpdateClassification,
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
        // Phase 9: AI検査官モード - 確信度が低い かつ 未承認 の部材のみ表示
        // （承認済みを除外しないと、レビューしても一覧から消えず「残り件数」が見えない）
        if (isAiReviewMode) {
            result = result.filter(m =>
                (m.confidence_score ?? m.confidence ?? 1.0) < confidenceThreshold && !m.is_confirmed
            );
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
                id: `GROUP:${rep.type}:${rep.name}`, // Virtual ID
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

    // S1-1: 一括承認（is_confirmed=true）
    const handleBulkConfirm = useCallback(async () => {
        if (selectedMemberIds.length === 0) return;
        // 確認は強いては求めない（is_confirmed は可逆フラグなので削除より弱い）

        setIsConfirming(true);
        try {
            await bulkConfirmMembers(selectedMemberIds);
            toast.success(`${selectedMemberIds.length}件の部材を承認しました`);
            clearSelection();
        } catch (e: unknown) {
            const message = e instanceof Error ? e.message : String(e);
            toast.error(`承認に失敗しました: ${message}`);
        } finally {
            setIsConfirming(false);
        }
    }, [selectedMemberIds, bulkConfirmMembers, clearSelection]);

    // 一括削除
    const handleBulkDelete = useCallback(async () => {
        if (selectedMemberIds.length === 0) return;
        if (!confirm(`${selectedMemberIds.length}件の部材を削除しますか？`)) return;

        setIsDeleting(true);
        try {
            for (const id of selectedMemberIds) {
                await membersApi.delete(id);
            }
            toast.success(`${selectedMemberIds.length}件の部材を削除しました`);
            clearSelection();
            if (currentProject) {
                await fetchProject(currentProject.id);
            }
        } catch (e: unknown) {
            const message = e instanceof Error ? e.message : String(e);
            toast.error(`削除に失敗しました: ${message}`);
        } finally {
            setIsDeleting(false);
        }
    }, [selectedMemberIds, clearSelection, currentProject, fetchProject]);

    const handleUpdateData = useCallback((rowIndex: number, columnId: string, value: unknown) => {
        const rowData = data[rowIndex];
        if (!rowData) return;

        let finalValue = value;

        // 数値型カラムのバリデーション強化 + MM変換 (UI:mm -> DB:m)
        if (['width', 'depth', 'height', 'pos_x', 'pos_y', 'pos_z'].includes(columnId)) {
            const numValue = parseFloat(value as string);
            if (isNaN(numValue)) {
                toast.error(`${columnId} には有効な数値を入力してください`);
                return;
            }
            // 寸法は0以上であることを保証 (座標は負の値も許容)
            if (['width', 'depth', 'height'].includes(columnId) && numValue < 0) {
                toast.error(`${columnId} には0以上の値を入力してください`);
                return;
            }
            // MM -> Meter Conversion
            finalValue = numValue / 1000.0;
        }

        if (isGroupMode) {
            // Bulk Update (Optimized)
            if (rowData._isGroup) {
                // Update all members with same Type and Name
                updateMembersBy(
                    { type: rowData.type, name: rowData.name },
                    { [columnId]: finalValue }
                );
                return;
            }
        }

        // Single Update
        updateMember(rowData.id, { [columnId]: finalValue });
    }, [data, updateMember, updateMembersBy, isGroupMode]);

    const columns = useMemo(() => [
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
            const index = rawData.findIndex(m => m.id === row.id) + 1;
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
                        updateData={handleUpdateData}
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
            header: '幅 (mm)',
            size: 80,
            cell: info => (
                <div className="text-right pr-4">
                    <EditableCell
                        value={Math.round((info.getValue() || 0) * 1000)}
                        row={info.row}
                        column={info.column}
                        table={info.table}
                        updateData={handleUpdateData}
                        type="number"
                        editable={!info.row.original.is_locked && !info.row.original.is_deleted}
                    />
                </div>
            ),
        }),
        columnHelper.accessor('depth', {
            header: '奥 (mm)',
            size: 80,
            cell: info => (
                <div className="text-right pr-4">
                    <EditableCell
                        value={Math.round((info.getValue() || 0) * 1000)}
                        row={info.row}
                        column={info.column}
                        table={info.table}
                        updateData={handleUpdateData}
                        type="number"
                        editable={!info.row.original.is_locked && !info.row.original.is_deleted}
                    />
                </div>
            ),
        }),
        columnHelper.accessor('height', {
            header: '高 (mm)',
            size: 80,
            cell: info => (
                <div className="text-right pr-4">
                    <EditableCell
                        value={Math.round((info.getValue() || 0) * 1000)}
                        row={info.row}
                        column={info.column}
                        table={info.table}
                        updateData={handleUpdateData}
                        type="number"
                        editable={!info.row.original.is_locked && !info.row.original.is_deleted}
                    />
                </div>
            ),
        }),
        columnHelper.accessor('pos_x', {
            header: 'X (mm)',
            size: 90,
            cell: info => {
                if (info.row.original._isGroup) return <div className="text-center text-zinc-500">-</div>;
                return (
                    <div className="text-right pr-4 text-zinc-400">
                        <EditableCell
                            value={Math.round((info.getValue() as number || 0) * 1000)}
                            row={info.row}
                            column={info.column}
                            table={info.table}
                            updateData={handleUpdateData}
                            type="number"
                        />
                    </div>
                );
            },
        }),
        columnHelper.accessor('pos_y', {
            header: 'Y (mm)',
            size: 90,
            cell: info => {
                if (info.row.original._isGroup) return <div className="text-center text-zinc-500">-</div>;
                return (
                    <div className="text-right pr-4 text-zinc-400">
                        <EditableCell
                            value={Math.round((info.getValue() as number || 0) * 1000)}
                            row={info.row}
                            column={info.column}
                            table={info.table}
                            updateData={handleUpdateData}
                            type="number"
                        />
                    </div>
                );
            },
        }),
        columnHelper.accessor('pos_z', {
            header: 'Z (mm)',
            size: 80,
            cell: info => {
                if (info.row.original._isGroup) return <div className="text-center text-zinc-500">-</div>;
                return (
                    <div className="text-right pr-4 text-zinc-400">
                        <EditableCell
                            value={Math.round((info.getValue() as number || 0) * 1000)}
                            row={info.row}
                            column={info.column}
                            table={info.table}
                            updateData={handleUpdateData}
                            type="number"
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
                        onChange={(e) => handleUpdateData(info.row.index, 'formwork_type', e.target.value)}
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
                        onChange={(e) => handleUpdateData(info.row.index, 'location_type', e.target.value)}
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
            header: '型枠面積 (m²)',
            size: 100,
            cell: info => {
                const value = info.getValue();
                return (
                    <div className="text-right pr-4 font-semibold text-accent">
                        {typeof value === 'number' ? value.toFixed(2) : '-'}
                    </div>
                );
            },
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
                if (conf !== undefined && conf < 1.0 && !m.is_confirmed) {
                    return (
                        <div
                            className="text-center text-amber-400 text-xs cursor-help"
                            title={`AI読取の確信度 ${(conf * 100).toFixed(0)}%（未承認）`}
                        >
                            {(conf * 100).toFixed(0)}%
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
    ], [handleUpdateData, rawData]);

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

    return (
        <div className="spreadsheet-panel" role="region" aria-label="部材一覧スプレッドシート">
            <div className="spreadsheet-header flex justify-between items-center">
                <div className="flex gap-4 items-center">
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
                            📑 内訳書
                        </button>
                    </div>
                    {selectedMemberIds.length > 0 && (
                        <span className="text-blue-400 font-bold">{selectedMemberIds.length} 件選択中</span>
                    )}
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
                <div className={`flex items-center gap-3 ${activeTab === 'breakdown' ? 'hidden' : ''}`}>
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
                    {selectedMemberIds.length > 0 && (
                        <button
                            onClick={() => setShowBulkEdit(true)}
                            aria-label={`選択中の${selectedMemberIds.length}件を一括編集`}
                            className="px-3 py-1 text-xs bg-blue-900/50 hover:bg-blue-800 text-blue-200 rounded flex items-center gap-1"
                        >
                            {`✏️ ${selectedMemberIds.length}件一括編集`}
                        </button>
                    )}
                    {/* 一括承認ボタン (S1-1) */}
                    {selectedMemberIds.length > 0 && (
                        <button
                            onClick={handleBulkConfirm}
                            disabled={isConfirming}
                            aria-label={`選択中の${selectedMemberIds.length}件を承認`}
                            title="選択中の部材を確認済みにする（確信度レビュー完了）"
                            className="px-3 py-1 text-xs bg-emerald-900/50 hover:bg-emerald-800 text-emerald-200 rounded flex items-center gap-1 disabled:opacity-50"
                        >
                            {isConfirming ? '承認中...' : `✅ ${selectedMemberIds.length}件承認`}
                        </button>
                    )}
                    {/* 一括削除ボタン */}
                    {selectedMemberIds.length > 0 && (
                        <button
                            onClick={handleBulkDelete}
                            disabled={isDeleting}
                            aria-label={`選択中の${selectedMemberIds.length}件を削除`}
                            className="px-3 py-1 text-xs bg-red-900/50 hover:bg-red-800 text-red-200 rounded flex items-center gap-1 disabled:opacity-50"
                        >
                            {isDeleting ? '削除中...' : `🗑️ ${selectedMemberIds.length}件削除`}
                        </button>
                    )}
                    {/* 全選択/解除 */}
                    <button
                        onClick={() => handleSelectAll(selectedMemberIds.length === 0)}
                        aria-label={selectedMemberIds.length > 0 ? '選択を全て解除' : '全て選択'}
                        className="px-2 py-1 text-xs bg-zinc-700 hover:bg-zinc-600 rounded"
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
                                🔍 AI検査官
                            </span>
                        </label>
                        {isAiReviewMode && (
                            <div className="flex items-center gap-1">
                                <label htmlFor="confidence-threshold" className="text-xs text-gray-500">確信度</label>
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
                    onApply={async (updates) => {
                        const ids = [...selectedMemberIds];
                        setShowBulkEdit(false);

                        // 型枠区分（仕上げ・部位）と寸法で経路を分ける。
                        // 区分は面積を変えないので一括APIで1回にまとめ、
                        // 寸法は幾何再計算が要るので従来どおり1件ずつ確定させる
                        const { formwork_type, location_type, ...dimensions } = updates as {
                            formwork_type?: FormworkType;
                            location_type?: LocationType;
                        } & Record<string, unknown>;

                        const messages: string[] = [];
                        if (formwork_type || location_type) {
                            const changed = await bulkUpdateClassification(ids, {
                                ...(formwork_type ? { formwork_type } : {}),
                                ...(location_type ? { location_type } : {}),
                            });
                            // 件数はサーバの実績を出す（ロック済みは変更されない）
                            if (changed > 0) messages.push(`${changed}件の型枠区分を変更しました`);
                        }
                        if (Object.keys(dimensions).length > 0) {
                            ids.forEach(id => updateMember(id, dimensions as Partial<Member>));
                            messages.push(`${ids.length}件の寸法を更新しました`);
                        }

                        if (messages.length > 0) toast.success(messages.join(' / '));
                        clearSelection();
                    }}
                    onClose={() => setShowBulkEdit(false)}
                />
            )}

            {/* Table (Header + Virtualized Body) */}
            {activeTab === 'members' ? (
                <SpreadsheetTable
                    table={table}
                    data={data}
                    selectedMemberIds={selectedMemberIds}
                    selectMember={selectMember}
                    isGroupMode={isGroupMode}
                />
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
        </div>
    );
};
