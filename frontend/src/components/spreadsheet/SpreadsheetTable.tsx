'use client';
import { needsInputReview } from '@/utils/memberInputStatus';

import React, { useCallback, useMemo, useRef, useState } from 'react';
import {
    flexRender,
    Table,
    Row,
} from '@tanstack/react-table';
import { defaultRangeExtractor, useVirtualizer, type Range } from '@tanstack/react-virtual';
import { toast } from 'sonner';
import { Member } from '@/store/useProjectStore';
import { revealCellHorizontally } from '../EditableCell';
import tableStyles from './SpreadsheetTable.module.css';

interface SpreadsheetTableProps {
    table: Table<Member>;
    data: Member[];
    selectedMemberIds: string[];
    selectMember: (id: string) => void;
    isGroupMode: boolean;
}

/**
 * 描く行の一覧に、フォーカスのある行を足す。スクロールで画面から離れても行を消さない
 * （消すと編集中の入力とフォーカスが一緒に消える）
 */
export function includeActiveRow(base: number[], active: number | null): number[] {
    if (active === null || active < 0 || base.includes(active)) return base;
    return [...base, active].sort((a, b) => a - b);
}

export const SpreadsheetTable = ({
    table,
    data,
    selectedMemberIds,
    selectMember,
    isGroupMode,
}: SpreadsheetTableProps) => {
    const { rows } = table.getRowModel();
    const parentRef = useRef<HTMLDivElement>(null);
    const headerRef = useRef<HTMLDivElement>(null);

    const [activeRowId, setActiveRowId] = useState<string | null>(null);
    const activeIndex = useMemo(
        () => (activeRowId === null ? null : rows.findIndex(r => r.id === activeRowId)),
        [rows, activeRowId],
    );
    const rangeExtractor = useCallback(
        (range: Range) => includeActiveRow(defaultRangeExtractor(range), activeIndex),
        [activeIndex],
    );

    const rowVirtualizer = useVirtualizer({
        count: rows.length,
        getScrollElement: () => parentRef.current,
        estimateSize: () => 35,
        overscan: 10,
        rangeExtractor,
    });

    // 双方向同期: 図面などで選択が変わった時だけ、その行が見えるようにスクロールする。
    // rows を監視すると保存のたびに最後に選択した行へ戻り、キーボードで離れた行が消える。
    // 表の行のクリックではスクロールしない（押された行は見えている。'center' の時は
    // 1 回目のクリックで行が動き、2 回目が別の行に当たって別の部材へ保存された。
    // 2026-11-06 に実測で確認）。'auto' は見えていれば動かない
    const rowsRef = useRef(rows);
    rowsRef.current = rows;
    const selectedFromRowRef = useRef(false);
    React.useEffect(() => {
        if (selectedFromRowRef.current) {
            selectedFromRowRef.current = false;
            return;
        }
        if (selectedMemberIds.length === 0) return;

        const lastSelectedId = selectedMemberIds[selectedMemberIds.length - 1];
        const rowIndex = rowsRef.current.findIndex(row => row.original.id === lastSelectedId);

        if (rowIndex !== -1 && parentRef.current) {
            rowVirtualizer.scrollToIndex(rowIndex, { align: 'auto' });
        }
        // eslint-disable-next-line react-hooks/exhaustive-deps -- rowVirtualizer は安定。選択の変化だけで動かす
    }, [selectedMemberIds]);

    // 選択でプロパティ欄が開くと表の幅が狭まり、右端の押したセルが隠れることがある。
    // 隠れたまま打たせないように横だけ動かす（縦は動かさない。押した行をずらさない）
    React.useLayoutEffect(() => {
        const body = parentRef.current;
        const box = document.activeElement?.closest('[data-ss-cell]');
        if (!body || !box || !body.contains(box)) return;
        revealCellHorizontally(body, box);
    }, [selectedMemberIds]);

    return (
        <>
            {/* Header */}
            <div className={`spreadsheet-table-header ${tableStyles.header}`}>
                <div ref={headerRef}>
                    {table.getHeaderGroups().map(headerGroup => (
                        <div key={headerGroup.id} className={`flex border-b border-zinc-700 ${tableStyles.tableWidth}`}
                            /* eslint-disable-next-line react/forbid-component-props, react/forbid-dom-props */
                            style={{ '--table-width': `${table.getTotalSize()}px` } as React.CSSProperties}>
                            {headerGroup.headers.map(header => (
                                <div
                                    key={header.id}
                                    onClick={header.column.getToggleSortingHandler()}
                                    className={`spreadsheet-th flex items-center ${tableStyles.column} ${header.id === 'name' ? 'pl-4 justify-start' : 'justify-center'}`}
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
            </div>

            {/* Virtualized Body */}
            <div ref={parentRef} className="spreadsheet-body outline-none" data-cell-grid tabIndex={-1} onScroll={event => {
                if (headerRef.current) {
                    // 本体の横位置だけを同期し、縦スクロールは既存の仮想化へ任せる。
                    headerRef.current.style.transform = `translateX(${-event.currentTarget.scrollLeft}px)`;
                }
            }}
                onFocus={event => {
                    const rowId = event.target.closest('[data-ss-row]')?.getAttribute('data-row-id');
                    if (rowId) setActiveRowId(rowId);
                }}
                onBlur={event => {
                    const body = parentRef.current;
                    const next = event.relatedTarget as Node | null;
                    // 表の中での移動と、別の窓へ移っただけの時は行を保つ
                    if (next && body?.contains(next)) return;
                    if (document.activeElement && body?.contains(document.activeElement)) return;
                    setActiveRowId(null);
                }}
                onKeyDown={event => {
                    // セルを選んでいない時（行が表示から消えた後など）に打った文字は行き先が無い。
                    // 無言で捨てない。セルの中の打鍵はここへ来ても target が違う
                    if (event.target !== event.currentTarget || event.key.length !== 1) return;
                    if (event.ctrlKey || event.metaKey || event.altKey) return;
                    toast.warning('セルが選ばれていないため、打った文字は保存していません。入力するセルを選んでください', { id: 'cell-no-target' });
                }}
            >
                <div
                    className={`spreadsheet-virtualizer ${tableStyles.tableWidth}`}
                    /* eslint-disable-next-line react/forbid-component-props, react/forbid-dom-props */
                    style={{ height: `${rowVirtualizer.getTotalSize()}px`, '--table-width': `${table.getTotalSize()}px` } as React.CSSProperties}
                >
                    {rowVirtualizer.getVirtualItems().map((virtualRow) => {
                        const row = rows[virtualRow.index] as Row<Member>;
                        // @ts-expect-error _isGroup is a virtual property
                        const isSelected = selectedMemberIds.includes(row.original.id) || (row.original._isGroup && selectedMemberIds.length > 0 && false);
                        const isDeleted = row.original.is_deleted;
                        // 要確認部材は行全体をハイライト（主編集面で問題行を識別できるように）
                        const needsReview = needsInputReview(row.original) && !isDeleted;

                        // Group Separation Logic (Only in Non-Group Mode)
                        const prevRow = rows[virtualRow.index - 1];
                        const isNewGroup = !isGroupMode && prevRow && prevRow.original.type !== row.original.type;

                        return (
                            <div
                                key={row.id}
                                data-ss-row
                                data-row-id={row.id}
                                data-index={virtualRow.index}
                                ref={rowVirtualizer.measureElement}
                                onClick={() => {
                                    // @ts-expect-error _isGroup is a virtual property
                                    if (!row.original._isGroup) {
                                        if (!selectedMemberIds.includes(row.original.id)) {
                                            selectedFromRowRef.current = true;
                                            selectMember(row.original.id);
                                        }
                                    }
                                }}
                                className={`spreadsheet-row ${isSelected ? 'selected' : ''} ${isDeleted ? 'deleted' : ''} ${needsReview ? 'bg-red-950/40' : ''} ${isNewGroup ? 'spreadsheet-row-group-start' : ''}`}
                                /* eslint-disable-next-line react/forbid-component-props, react/forbid-dom-props */
                                style={{
                                    height: `${virtualRow.size}px`,
                                    transform: `translateY(${virtualRow.start}px)`,
                                }}
                            >
                                {row.getVisibleCells().map(cell => (
                                    <div
                                        key={cell.id}
                                        data-ss-cell
                                        className={`spreadsheet-cell ${tableStyles.column} ${cell.column.id === 'name' ? 'pl-4' : ''}`}
                                        /* eslint-disable-next-line react/forbid-component-props, react/forbid-dom-props */
                                        style={{ '--col-width': `${cell.column.getSize()}px` } as React.CSSProperties}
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
        </>
    );
};
