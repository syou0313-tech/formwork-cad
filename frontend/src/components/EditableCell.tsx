import React, { useState, useEffect, useRef } from 'react';

/**
 * Excel 級の編集セル（2026-07-28 フェーズ2-4 改修）
 *
 * 旧実装はダブルクリック編集のみで、Excel 熟練の顧客（檀社長）には
 * 移行体験の最大障壁だった。以下を追加:
 * - クリック/Tab でセル選択（フォーカス）・矢印キーで上下左右移動
 * - 文字を打つと即編集開始（Excel の置き換え入力）・F2/Enter でも編集開始
 * - 編集中: Enter=確定して下へ / Tab=確定して右へ / Escape=取り消し
 * - Excel からの複数セル貼り付け（TSV）: 選択セルを起点に右・下へ展開
 *
 * セル間の移動は DOM（td/tr）を辿る方式。テーブル実装（グループ化モード等）に
 * 依存せず、編集可能セル（[data-editable-cell]）だけを渡り歩く。
 */

interface EditableCellProps {
    value: string | number | undefined;
    row: { index: number };
    column: { id: string };
    table?: unknown;
    updateData: (rowIndex: number, columnId: string, value: unknown) => void;
    editable?: boolean;
    type?: 'text' | 'number';
}

const CELL_PASTE_EVENT = 'formwork-cell-paste';

// セル/行の目印。div ベースの仮想化テーブル（[data-ss-*]）と通常の <td>/<tr> の両対応
const CELL_SELECTOR = '[data-ss-cell], td';
const ROW_SELECTOR = '[data-ss-row], tr';

function findCell(box: Element | null | undefined): HTMLElement | null {
    return (box?.querySelector('[data-editable-cell]') as HTMLElement | null) ?? null;
}

function rowCells(rowBox: Element): Element[] {
    return Array.from(rowBox.children).filter(el => el.matches(CELL_SELECTOR));
}

/** 現在のセルから (dr, dc) 方向に最も近い編集セルを探す */
function findTargetCell(from: HTMLElement, dr: number, dc: number): HTMLElement | null {
    const cellBox = from.closest(CELL_SELECTOR);
    const rowBox = cellBox?.closest(ROW_SELECTOR);
    if (!cellBox || !rowBox) return null;

    if (dc !== 0) {
        const cells = rowCells(rowBox);
        let i = cells.indexOf(cellBox) + dc;
        while (i >= 0 && i < cells.length) {
            const cell = findCell(cells[i]);
            if (cell) return cell;
            i += dc;
        }
        return null;
    }
    const colIdx = rowCells(rowBox).indexOf(cellBox);
    let row: Element | null = dr > 0 ? rowBox.nextElementSibling : rowBox.previousElementSibling;
    while (row) {
        if (row.matches(ROW_SELECTOR)) {
            const cell = findCell(rowCells(row)[colIdx]);
            if (cell) return cell;
        }
        row = dr > 0 ? row.nextElementSibling : row.previousElementSibling;
    }
    return null;
}

export const EditableCell: React.FC<EditableCellProps> = ({
    value: initialValue,
    row,
    column,
    updateData,
    editable = true,
    type = 'text',
}) => {
    const [value, setValue] = useState(initialValue);
    const [isEditing, setIsEditing] = useState(false);
    const inputRef = useRef<HTMLInputElement>(null);
    const cellRef = useRef<HTMLDivElement>(null);

    useEffect(() => {
        setValue(initialValue);
    }, [initialValue]);

    useEffect(() => {
        if (isEditing && inputRef.current) {
            inputRef.current.focus();
            inputRef.current.select();
        }
    }, [isEditing]);

    // 複数セル貼り付けの受け口（起点セルが各セルへ CustomEvent で配る）
    useEffect(() => {
        const el = cellRef.current;
        if (!el || !editable) return;
        const onCellPaste = (e: Event) => {
            const text = (e as CustomEvent<string>).detail;
            const coerced = type === 'number' ? parseFloat(text) : text;
            if (type === 'number' && Number.isNaN(coerced as number)) return;
            setValue(coerced as string | number);
            updateData(row.index, column.id, coerced);
        };
        el.addEventListener(CELL_PASTE_EVENT, onCellPaste);
        return () => el.removeEventListener(CELL_PASTE_EVENT, onCellPaste);
    }, [editable, type, row.index, column.id, updateData]);

    const commit = (next: unknown = value) => {
        setIsEditing(false);
        if (next !== initialValue) {
            updateData(row.index, column.id, next);
        }
    };

    const moveFocus = (dr: number, dc: number) => {
        const el = cellRef.current;
        if (!el) return;
        requestAnimationFrame(() => {
            findTargetCell(el, dr, dc)?.focus();
        });
    };

    const onInputKeyDown = (e: React.KeyboardEvent) => {
        if (e.key === 'Enter') {
            e.preventDefault();
            commit();
            moveFocus(1, 0);
        } else if (e.key === 'Tab') {
            e.preventDefault();
            commit();
            moveFocus(0, e.shiftKey ? -1 : 1);
        } else if (e.key === 'Escape') {
            setIsEditing(false);
            setValue(initialValue);
            requestAnimationFrame(() => cellRef.current?.focus());
        }
    };

    const onDisplayKeyDown = (e: React.KeyboardEvent) => {
        if (e.key === 'Enter' || e.key === 'F2') {
            e.preventDefault();
            setIsEditing(true);
        } else if (e.key === 'Tab') {
            e.preventDefault();
            moveFocus(0, e.shiftKey ? -1 : 1);
        } else if (e.key === 'ArrowUp') {
            e.preventDefault();
            moveFocus(-1, 0);
        } else if (e.key === 'ArrowDown') {
            e.preventDefault();
            moveFocus(1, 0);
        } else if (e.key === 'ArrowLeft') {
            e.preventDefault();
            moveFocus(0, -1);
        } else if (e.key === 'ArrowRight') {
            e.preventDefault();
            moveFocus(0, 1);
        } else if (e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) {
            // Excel の「打ったら置き換え」
            e.preventDefault();
            setValue(e.key);
            setIsEditing(true);
        }
    };

    const onDisplayPaste = (e: React.ClipboardEvent) => {
        const text = e.clipboardData.getData('text/plain');
        if (!text) return;
        e.preventDefault();
        const rows = text.replace(/\r/g, '').split('\n').filter((r, i, a) => !(r === '' && i === a.length - 1));
        const anchor = cellRef.current;
        if (!anchor) return;
        rows.forEach((rowText, dr) => {
            rowText.split('\t').forEach((cellText, dc) => {
                let target: HTMLElement | null = anchor;
                for (let i = 0; i < dr && target; i++) target = findTargetCell(target, 1, 0);
                for (let i = 0; i < dc && target; i++) target = findTargetCell(target, 0, 1);
                target?.dispatchEvent(new CustomEvent(CELL_PASTE_EVENT, { detail: cellText.trim() }));
            });
        });
    };

    const onDisplayCopy = (e: React.ClipboardEvent) => {
        e.preventDefault();
        e.clipboardData.setData('text/plain', String(value ?? ''));
    };

    if (!editable) {
        return <span>{initialValue}</span>;
    }

    if (isEditing) {
        return (
            <input
                ref={inputRef}
                value={value as string | number | undefined}
                onChange={(e) => setValue(e.target.value)}
                onBlur={() => commit()}
                onKeyDown={onInputKeyDown}
                type={type}
                title="値を編集"
                className="editable-cell-input"
            />
        );
    }

    return (
        <div
            ref={cellRef}
            data-editable-cell
            tabIndex={0}
            className="editable-cell outline-none focus:ring-2 focus:ring-amber-400 focus:bg-amber-400/10 rounded-sm"
            onDoubleClick={() => setIsEditing(true)}
            onKeyDown={onDisplayKeyDown}
            onPaste={onDisplayPaste}
            onCopy={onDisplayCopy}
            title="クリックで選択 / 入力で編集 / 矢印キーで移動 / Excel貼り付け対応"
        >
            {value}
        </div>
    );
};
