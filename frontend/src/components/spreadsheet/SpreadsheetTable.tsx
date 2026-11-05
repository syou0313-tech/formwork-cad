'use client';
import { needsInputReview } from '@/utils/memberInputStatus';

import React, { useRef } from 'react';
import {
    flexRender,
    Table,
    Row,
} from '@tanstack/react-table';
import { useVirtualizer } from '@tanstack/react-virtual';
import { Member } from '@/store/useProjectStore';
import tableStyles from './SpreadsheetTable.module.css';

interface SpreadsheetTableProps {
    table: Table<Member>;
    data: Member[];
    selectedMemberIds: string[];
    selectMember: (id: string) => void;
    isGroupMode: boolean;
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

    const rowVirtualizer = useVirtualizer({
        count: rows.length,
        getScrollElement: () => parentRef.current,
        estimateSize: () => 35,
        overscan: 10,
    });

    // 双方向同期: selectedMemberIds の変更を検知してスクロール
    React.useEffect(() => {
        if (selectedMemberIds.length === 0) return;

        const lastSelectedId = selectedMemberIds[selectedMemberIds.length - 1];
        const rowIndex = rows.findIndex(row => row.original.id === lastSelectedId);

        if (rowIndex !== -1 && parentRef.current) {
            rowVirtualizer.scrollToIndex(rowIndex, { align: 'center' });
        }
    }, [selectedMemberIds, rows, rowVirtualizer]);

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
            <div ref={parentRef} className="spreadsheet-body" onScroll={event => {
                if (headerRef.current) {
                    // 本体の横位置だけを同期し、縦スクロールは既存の仮想化へ任せる。
                    headerRef.current.style.transform = `translateX(${-event.currentTarget.scrollLeft}px)`;
                }
            }}>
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
                                data-index={virtualRow.index}
                                ref={rowVirtualizer.measureElement}
                                onClick={() => {
                                    // @ts-expect-error _isGroup is a virtual property
                                    if (!row.original._isGroup) {
                                        if (!selectedMemberIds.includes(row.original.id)) {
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
