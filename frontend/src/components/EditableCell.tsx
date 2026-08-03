import React, { useState, useEffect, useRef } from 'react';

/**
 * Excel 級の編集セル（2026-07-28 フェーズ2-4 改修）
 *
 * 旧実装はダブルクリック編集のみで、Excel 熟練の顧客（檀社長）には
 * 移行体験の最大障壁だった。以下を追加:
 * - クリック/Tab でセル選択（フォーカス）・矢印キーで上下左右移動
 * - 文字を打つと即編集開始（Excel の置き換え入力）・F2/Enter でも編集開始
 * - 編集中: Enter=確定して下へ / Tab=確定して右へ / Escape=取り消し
 * - Excel からの複数セル貼り付け（TSV/CSV）: 選択セルを起点に右・下へ展開
 *
 * **キー移動だけ** DOM（div/td/tr）を辿る方式。テーブル実装（グループ化モード等）に
 * 依存せず、編集可能セル（[data-editable-cell]）だけを渡り歩く。
 *
 * 貼り付けは DOM を辿らない（2026-08-03 段階4-7）。
 * 旧実装は起点セルから DOM を辿って各セルへ CustomEvent を配っていたが、
 * 部材表は仮想化テーブル（@tanstack/react-virtual）で **画面に描かれている行しか
 * DOM に存在しない**。そのため 50 行貼っても十数行で行き止まりになり、
 * 残りが無言で捨てられていた（人は全部入ったと思い込む）。
 * いまは「行×列の表」に開いて親へ渡し、親が **行データの配列** に対して適用する。
 */

interface EditableCellProps {
    value: string | number | undefined;
    row: { index: number };
    column: { id: string };
    table?: unknown;
    updateData: (rowIndex: number, columnId: string, value: unknown) => void;
    /**
     * 複数セル貼り付けの適用先。**必須**。
     * 省略可能にすると「渡し忘れた画面だけ貼り付けが黙って消える」経路が復活するため、
     * 型で必ず受け取らせる。anchor は貼り付けの起点セル（この行・この列）。
     */
    onPasteMatrix: (
        anchor: { rowIndex: number; columnId: string },
        matrix: string[][],
    ) => void;
    editable?: boolean;
    type?: 'text' | 'number';
}

/**
 * クリップボードの文字列を 行×列 の表に開く
 *
 * Excel・スプレッドシートからのコピーはタブ区切り。タブが1つも無いときだけ、
 * CSV をそのまま貼ったものとしてカンマ区切りで読む（区切りは全体で1回だけ決める。
 * 行ごとに推測すると、同じ貼り付けの中で列数が食い違って取りこぼす）。
 */
export function parsePasteMatrix(text: string): string[][] {
    const normalized = text.replace(/\r\n?/g, '\n');
    const delimiter = normalized.includes('\t') ? '\t' : ',';
    const lines = normalized.split('\n');
    // 末尾の空行だけ落とす（Excel のコピーは末尾に改行が付く）。
    // 途中の空行は「その行は変更しない」の意味なので残す
    while (lines.length > 1 && lines[lines.length - 1].trim() === '') lines.pop();
    return lines.map(line => line.split(delimiter).map(cell => cell.trim()));
}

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
    onPasteMatrix,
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
        const matrix = parsePasteMatrix(text);
        if (matrix.length === 0) return;
        // DOM は辿らない。起点（行・列）と表だけを渡し、
        // 適用先の解決は行データの配列を持っている親に任せる
        onPasteMatrix({ rowIndex: row.index, columnId: column.id }, matrix);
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
                // 単位が m になり小数入力が普通になったため（0.8 等）、
                // 既定の step=1 のままだとブラウザが小数を不正値として扱う
                step={type === 'number' ? 'any' : undefined}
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
