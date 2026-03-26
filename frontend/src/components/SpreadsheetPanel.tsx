'use client';

import React, { useMemo, useRef, useCallback } from 'react';
import {
    useReactTable,
    getCoreRowModel,
    getSortedRowModel,
    flexRender,
    createColumnHelper,
    SortingState,
    Row,
} from '@tanstack/react-table';
import { useVirtualizer } from '@tanstack/react-virtual';
import { toast } from 'sonner';
import { useProjectStore, Member } from '@/store/useProjectStore';
import { EditableCell } from './EditableCell';
import { projectsApi, membersApi } from '@/services/api';

const ImportButton = () => {
    const fileInputRef = useRef<HTMLInputElement>(null);
    const { currentProject, currentFloorId, fetchProject } = useProjectStore();
    const [isUploading, setIsUploading] = React.useState(false);

    const handleFileChange = async (event: React.ChangeEvent<HTMLInputElement>) => {
        const file = event.target.files?.[0];
        if (!file || !currentProject || !currentFloorId) return;

        setIsUploading(true);

        const promise = (async () => {
            const res = await projectsApi.importDxf(currentProject.id, currentFloorId, file);
            await fetchProject(currentProject.id); // Refresh data
            return res;
        })();

        toast.promise(promise, {
            loading: 'DXFファイルを解析・インポート中...',
            success: (res) => `インポート完了: ${res.count} 部材を追加しました`,
            error: (err) => `インポート失敗: ${err.message || '不明なエラー'}`,
        });

        try {
            await promise;
        } catch (error) {
            console.error('Import failed:', error);
        } finally {
            setIsUploading(false);
            if (fileInputRef.current) fileInputRef.current.value = '';
        }
    };

    return (
        <>
            <input
                id="dxf-import-input"
                type="file"
                ref={fileInputRef}
                onChange={handleFileChange}
                accept=".dxf"
                title="DXFファイルを選択"
                className="hidden"
            />
            <button
                onClick={() => fileInputRef.current?.click()}
                disabled={isUploading}
                className="bg-blue-900/50 hover:bg-blue-900 text-blue-200 px-2 py-1 rounded text-xs no-underline flex items-center gap-1 disabled:opacity-50"
                title="JWW/DXFインポート"
            >
                {isUploading ? '⏳ インポート中...' : '📥 DXFインポート'}
            </button>
        </>
    );
};

const columnHelper = createColumnHelper<Member>();

const CalculationSummaryPanel = () => {
    const {
        calculationMode,
        setCalculationMode,
        calculationResult,
        fetchCalculation,
        isLoading
    } = useProjectStore();

    const handleModeChange = (mode: 'standard' | 'net' | 'diff') => {
        setCalculationMode(mode);
    };

    // if (!calculationResult) return null; // REMOVED: Always show toolbar

    return (
        <div className="bg-zinc-900 border-b border-zinc-700 p-2 text-sm">
            <div className="flex items-center justify-between mb-2">
                <div className="flex items-center gap-2 bg-zinc-800 p-1 rounded">
                    {(['standard', 'net', 'diff'] as const).map((mode) => (
                        <button
                            key={mode}
                            onClick={() => handleModeChange(mode)}
                            className={`px-3 py-1 rounded text-xs transition-colors ${calculationMode === mode
                                ? 'bg-accent text-white font-bold'
                                : 'text-zinc-400 hover:text-zinc-200'
                                }`}
                        >
                            {mode === 'standard' ? '標準' : mode === 'net' ? '実質' : '差分'}
                        </button>
                    ))}
                </div>
                <div className="flex items-center gap-4">
                    {calculationResult ? (
                        <>
                            <div className="text-zinc-300">
                                型枠総面積: <span className="text-xl font-bold text-accent">{calculationResult.total_formwork_area?.toFixed(2) ?? '-'} m²</span>
                            </div>
                            {calculationMode === 'diff' && calculationResult.difference && (
                                <div className="text-zinc-400 text-xs">
                                    差分: <span className="text-red-400">{calculationResult.difference.formwork_area > 0 ? '+' : ''}{calculationResult.difference.formwork_area} m²</span> ({calculationResult.difference.description})
                                </div>
                            )}
                        </>
                    ) : (
                        <div className="text-zinc-500 text-xs">
                            未計算 (積算を実行してください)
                        </div>
                    )}

                    {/* Import Button (Always Visible) */}
                    <div className="flex items-center gap-1 border-l border-zinc-700 pl-4 ml-4">
                        <ImportButton />
                    </div>

                    {/* Export Buttons (Always Visible) */}
                    <div className="flex items-center gap-1 border-l border-zinc-700 pl-4 ml-4">
                        <span className="text-xs text-zinc-500 mr-2">出力:</span>
                        <a
                            href={`/api/projects/${useProjectStore.getState().currentProject?.id}/export/csv`}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="bg-zinc-800 hover:bg-zinc-700 text-zinc-300 px-2 py-1 rounded text-xs no-underline flex items-center gap-1"
                            title="CSV出力"
                        >
                            📄 CSV
                        </a>
                        <a
                            href={`/api/projects/${useProjectStore.getState().currentProject?.id}/export/excel`}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="bg-green-900/50 hover:bg-green-900 text-green-200 px-2 py-1 rounded text-xs no-underline flex items-center gap-1"
                            title="Excel出力"
                        >
                            📊 Excel
                        </a>
                        <a
                            href={`/api/projects/${useProjectStore.getState().currentProject?.id}/export/dxf`}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="bg-yellow-900/50 hover:bg-yellow-900 text-yellow-200 px-2 py-1 rounded text-xs no-underline flex items-center gap-1"
                            title="JWW(DXF)出力"
                        >
                            📐 JWW(DXF)
                        </a>
                    </div>

                    <button
                        onClick={() => fetchCalculation()}
                        disabled={isLoading}
                        className="p-1 hover:bg-zinc-800 rounded text-zinc-400 disabled:opacity-50 ml-2"
                        title="積算結果を更新"
                    >
                        🔄
                    </button>
                </div>
            </div>

            {/* Diff Detailed View (Optional) */}
            {calculationResult && calculationMode === 'diff' && calculationResult.difference && (
                <div className="grid grid-cols-2 gap-4 text-xs mt-2 p-2 bg-zinc-950 rounded">
                    <div>
                        <div className="text-zinc-500 mb-1">標準モード (Standard)</div>
                        <div className="flex justify-between">
                            <span>面積:</span>
                            <span>{calculationResult.standard?.total_formwork_area?.toFixed(2)} m²</span>
                        </div>
                    </div>
                    <div>
                        <div className="text-zinc-500 mb-1">実質モード (Net)</div>
                        <div className="flex justify-between">
                            <span>面積:</span>
                            <span>{calculationResult.net?.total_formwork_area?.toFixed(2)} m²</span>
                        </div>
                    </div>
                </div>
            )}
        </div>
    );
};
// Removed duplicate closing brace/Logic which was in original file.
// The original code had:
//   if (!calculationResult) return null;
//   return ( ... );
// };
// So I am replacing lines 90-188 with the above block.


export const SpreadsheetPanel = () => {
    const [isGroupMode, setIsGroupMode] = React.useState(false);
    const [filterText, setFilterText] = React.useState('');
    const [filterType, setFilterType] = React.useState<string>('');
    const [isDeleting, setIsDeleting] = React.useState(false);
    // Phase 9: 検査官モード
    const [isAiReviewMode, setIsAiReviewMode] = React.useState(false);
    const [confidenceThreshold, setConfidenceThreshold] = React.useState(0.7);

    const {
        currentProject,
        currentFloorId,
        selectedMemberIds,
        selectMember,
        clearSelection,
        updateMember,
        updateMembersBy,
        fetchProject,
    } = useProjectStore();

    const rawData = useMemo(() => {
        if (!currentProject || !currentFloorId) return [] as Member[];
        const floor = currentProject.floors.find(f => f.id === currentFloorId);
        return floor ? floor.members : ([] as Member[]);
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
        // Phase 9: AI検査官モード - 確信度が低い部材のみ表示
        if (isAiReviewMode) {
            result = result.filter(m => (m.confidence ?? 1.0) < confidenceThreshold);
        }
        return result;
    }, [rawData, filterText, filterType, isAiReviewMode, confidenceThreshold]);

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
                // @ts-expect-error _isGroup is a virtual property
                if (!m._isGroup) selectMember(m.id);
            });
        } else {
            clearSelection();
        }
    }, [data, selectMember, clearSelection]);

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
            // @ts-expect-error _isGroup is a virtual property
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
            // インデックスに基づいた連番（実際にはソート後の順序等に依存するため、本来はDBかStoreで採番すべきだが、
            // 現状の要件に基づき「表示上の連番」として実装）
            // 注意: data全体からのインデックスを取得するには rowVirtualizer 等が必要だが
            // ここでは簡易的に row.id を元にするか、あるいは data から探す必要がある。
            // ユーザーは「全ての部材に対応したか確認」することを望んでいるため、
            // 確実に一意な符号を生成する。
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
                    />
                    {/* @ts-expect-error _isGroup is a virtual property */}
                    {info.row.original._isGroup && (
                        <span className="text-xs bg-zinc-700 text-zinc-300 px-1.5 rounded ml-2">
                            {/* @ts-expect-error _count is a virtual property */}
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
                    />
                </div>
            ),
        }),
        columnHelper.accessor('pos_x', {
            header: 'X (mm)',
            size: 90,
            cell: info => {
                // @ts-expect-error _isGroup is a virtual property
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
                // @ts-expect-error _isGroup is a virtual property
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
                // @ts-expect-error _isGroup is a virtual property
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
        columnHelper.accessor(m => {
            const mode = useProjectStore.getState().calculationMode;
            // Phase 4: Prioritize SFCGAL result for higher precision if available
            const area = mode === 'standard'
                ? (m.formwork_area_sfcgal ?? m.formwork_area)
                : m.formwork_area;
            return area;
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
        columnHelper.accessor('is_locked', {
            header: '🔒',
            size: 50,
            cell: info => <div className="text-center">{info.getValue() ? <span title="Locked">🔒</span> : ''}</div>,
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

    const { rows } = table.getRowModel();
    const parentRef = useRef<HTMLDivElement>(null);

    const rowVirtualizer = useVirtualizer({
        count: rows.length,
        getScrollElement: () => parentRef.current,
        estimateSize: () => 35,
        overscan: 10,
    });

    // 双方向同期: selectedMemberIds の変更を検知してスクロール
    // 最後に選択されたIDへスクロールする (複数選択時は最後のものを優先)
    React.useEffect(() => {
        if (selectedMemberIds.length === 0) return;

        const lastSelectedId = selectedMemberIds[selectedMemberIds.length - 1];
        const rowIndex = rows.findIndex(row => row.original.id === lastSelectedId);

        if (rowIndex !== -1 && parentRef.current) {
            rowVirtualizer.scrollToIndex(rowIndex, { align: 'center' });
        }
    }, [selectedMemberIds, rows, rowVirtualizer]);

    return (
        <div className="spreadsheet-panel">
            <div className="spreadsheet-header flex justify-between items-center">
                <div className="flex gap-4 items-center">
                    <span>部材一覧 ({data.length} 件)</span>
                    {selectedMemberIds.length > 0 && (
                        <span className="text-blue-400 font-bold">{selectedMemberIds.length} 件選択中</span>
                    )}
                </div>
                <div className="flex items-center gap-3">
                    {/* フィルタ検索 */}
                    <input
                        type="text"
                        placeholder="名称で検索..."
                        value={filterText}
                        onChange={(e) => setFilterText(e.target.value)}
                        className="px-2 py-1 text-xs bg-zinc-800 border border-zinc-600 rounded w-32 focus:border-blue-500 focus:outline-none"
                    />
                    {/* 種別フィルタ */}
                    <select
                        value={filterType}
                        onChange={(e) => setFilterType(e.target.value)}
                        title="種別でフィルタ"
                        className="px-2 py-1 text-xs bg-zinc-800 border border-zinc-600 rounded focus:border-blue-500 focus:outline-none"
                    >
                        <option value="">全種別</option>
                        {memberTypes.map(t => (
                            <option key={t} value={t}>{t}</option>
                        ))}
                    </select>
                    {/* 一括削除ボタン */}
                    {selectedMemberIds.length > 0 && (
                        <button
                            onClick={handleBulkDelete}
                            disabled={isDeleting}
                            className="px-3 py-1 text-xs bg-red-900/50 hover:bg-red-800 text-red-200 rounded flex items-center gap-1 disabled:opacity-50"
                        >
                            {isDeleting ? '削除中...' : `🗑️ ${selectedMemberIds.length}件削除`}
                        </button>
                    )}
                    {/* 全選択/解除 */}
                    <button
                        onClick={() => handleSelectAll(selectedMemberIds.length === 0)}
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
                                onChange={(e) => setIsAiReviewMode(e.target.checked)}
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

            {/* Header */}
            <div className="spreadsheet-table-header">
                {table.getHeaderGroups().map(headerGroup => (
                    <div key={headerGroup.id} className="flex border-b border-zinc-700">
                        {headerGroup.headers.map(header => (
                            <div
                                key={header.id}
                                onClick={header.column.getToggleSortingHandler()}
                                className={`spreadsheet-th flex items-center ${header.id === 'name' ? 'pl-4 justify-start' : 'justify-center'}`}
                                /* eslint-disable-next-line react/forbid-component-props, react/forbid-dom-props */
                                style={{ '--col-width': `${header.getSize()}px` } as React.CSSProperties}
                            >
                                <div className="flex items-center gap-1">
                                    {flexRender(header.column.columnDef.header, header.getContext())}
                                    {{
                                        asc: ' 🔼',
                                        desc: ' 🔽',
                                    }[header.column.getIsSorted() as string] ?? null}
                                </div>
                            </div>
                        ))}
                    </div>
                ))}
            </div>

            {/* Virtualized Body */}
            <div ref={parentRef} className="spreadsheet-body">
                <div
                    className="spreadsheet-virtualizer"
                    /* eslint-disable-next-line react/forbid-component-props, react/forbid-dom-props */
                    style={{ height: `${rowVirtualizer.getTotalSize()}px` }}
                >
                    {rowVirtualizer.getVirtualItems().map((virtualRow) => {
                        const row = rows[virtualRow.index] as Row<Member>;
                        // @ts-expect-error _isGroup is a virtual property
                        const isSelected = selectedMemberIds.includes(row.original.id) || (row.original._isGroup && selectedMemberIds.length > 0 && false); // Simplified selection for groups
                        const isDeleted = row.original.is_deleted;

                        // Group Separation Logic (Only in Non-Group Mode)
                        const prevRow = rows[virtualRow.index - 1];
                        const isNewGroup = !isGroupMode && prevRow && prevRow.original.type !== row.original.type;

                        return (
                            <div
                                key={row.id}
                                data-index={virtualRow.index}
                                ref={rowVirtualizer.measureElement}
                                onClick={() => {
                                    // @ts-expect-error _isGroup is a virtual property
                                    if (!row.original._isGroup) {
                                        // Simple Click: Select if not selected. Do not deselect if already selected (stabilizes dblclick).
                                        // To deselect, we would need a different interaction or toggle logic, 
                                        // but for now, let's prioritize stability and standard "Click to Select" behavior.
                                        if (!selectedMemberIds.includes(row.original.id)) {
                                            selectMember(row.original.id);
                                        }
                                    }
                                }}
                                className={`spreadsheet-row ${isSelected ? 'selected' : ''} ${isDeleted ? 'deleted' : ''} ${isNewGroup ? 'spreadsheet-row-group-start' : ''}`}
                                /* eslint-disable-next-line react/forbid-component-props, react/forbid-dom-props */
                                style={{
                                    height: `${virtualRow.size}px`,
                                    transform: `translateY(${virtualRow.start}px)`,
                                }}
                            >
                                {row.getVisibleCells().map(cell => (
                                    <div
                                        key={cell.id}
                                        className={`spreadsheet-cell ${cell.column.id === 'name' ? 'pl-4' : ''}`}
                                    >
                                        {flexRender(cell.column.columnDef.cell, cell.getContext())}
                                    </div>
                                ))}
                            </div>
                        );
                    })}
                    {data.length === 0 && (
                        <div className="spreadsheet-empty">
                            この階に部材はありません。
                        </div>
                    )}
                </div>
            </div>
        </div>
    );
};
