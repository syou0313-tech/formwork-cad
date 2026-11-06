import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { toast } from 'sonner';

/**
 * 表のセル入力（2026-11-06 作り直し）
 *
 * 動きは Excel に合わせる:
 * - クリック/Tab/Enter/矢印でセルを選ぶ。打鍵は値の置き換え
 * - 編集の開始は F2 かダブルクリック（全体が選択された状態で始まる）
 * - Enter=確定して下へ / Shift+Enter=上へ / Tab=右へ / Shift+Tab=左へ / Esc=破棄
 * - Excel からの複数セル貼り付け（TSV/CSV）: 選択セルを起点に右・下へ展開
 *
 * **選択中も本物の入力欄にフォーカスを置く**（mode='select'）。
 * 旧実装は 1 文字目を自前で入れてから全選択していたので、2 文字目が 1 文字目を
 * 置き換えて 3.5 が 0.5 になっていた。いまは全選択された入力欄へブラウザが直接打つので、
 * 文字を自前で組み立てる処理そのものが無い。日本語入力の変換も同じ理由で始まる。
 *
 * **表示の値は手元に持たない**（常に親の value から作る）。編集中の文字列だけを
 * draft に持つので、保存の応答や再取得で value が変わっても入力は失われず、
 * 拒否された値が画面に残ることもない。保存の方式はここでは知らない（updateData を呼ぶだけ）。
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
    value: string | number | null | undefined;
    /** 行は id で指す。行番号は並べ替え・絞り込み・再取得でずれるので保存先の特定に使わない */
    row: { id: string };
    column: { id: string };
    table?: unknown;
    /**
     * 確定した文字列を渡す。ok:false を返すと拒否として編集を続ける。
     * 保存の成否はここでは待たない（失敗すれば親が value を戻す）。
     * rowId は確定で行の id が変わる時の新しい id（グループ表示の名称変更）。
     */
    updateData: (rowId: string, columnId: string, value: unknown) => { ok?: boolean; rowId?: string } | void;
    /**
     * 複数セル貼り付けの適用先。**必須**。
     * 省略可能にすると「渡し忘れた画面だけ貼り付けが黙って消える」経路が復活するため、
     * 型で必ず受け取らせる。anchor は貼り付けの起点セル（この行・この列）。
     */
    onPasteMatrix: (
        anchor: { rowId: string; columnId: string },
        matrix: string[][],
    ) => void;
    editable?: boolean;
    type?: 'text' | 'number';
    /** 値が無い時に薄く出す文字（未入力を 0 に見せない）。保存値にはならない */
    placeholder?: string;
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
// 行が消えた時にフォーカスを預ける表の本体（tabIndex=-1）
const GRID_SELECTOR = '[data-cell-grid]';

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
    let expectedIndex = dataIndexOf(rowBox);
    while (row) {
        if (row.matches(ROW_SELECTOR)) {
            // 編集中の行はスクロールで離れても描き続けるので、DOM の隣が表の隣とは限らない。
            // 間の行が描かれていない時は遠い行へ飛ばない（別の部材を触らせないため）
            const index = dataIndexOf(row);
            if (expectedIndex !== null && index !== null) {
                expectedIndex += dr > 0 ? 1 : -1;
                if (index !== expectedIndex) return null;
            }
            const cell = findCell(rowCells(row)[colIdx]);
            if (cell) return cell;
        }
        row = dr > 0 ? row.nextElementSibling : row.previousElementSibling;
    }
    return null;
}

function dataIndexOf(rowBox: Element): number | null {
    const raw = rowBox.getAttribute('data-index');
    return raw === null ? null : Number(raw);
}

/** セルの位置（行の id と列の番号）。確定で行が作り直された時に引き直すために控える */
function cellPosition(el: Element): { rowId: string | null; colIndex: number } | null {
    const cellBox = el.closest(CELL_SELECTOR);
    const rowBox = cellBox?.closest(ROW_SELECTOR);
    if (!cellBox || !rowBox) return null;
    return { rowId: rowBox.getAttribute('data-row-id'), colIndex: rowCells(rowBox).indexOf(cellBox) };
}

/** 行の id と列の番号からセルを探す。描かれていなければ null */
function findCellAt(grid: Element, rowId: string, colIndex: number): HTMLElement | null {
    const rowBox = Array.from(grid.querySelectorAll('[data-ss-row]'))
        .find(r => r.getAttribute('data-row-id') === rowId);
    return rowBox ? findCell(rowCells(rowBox)[colIndex]) : null;
}

/**
 * セルが表の本体の横方向に隠れていたら、見えるように横だけ動かす。
 * 縦は動かさない（押した行がずれると 2 回目のクリックが別の行に当たる）。
 * 本体より広いセルは左端を優先する。
 */
export function revealCellHorizontally(body: HTMLElement, box: Element) {
    const left = body.getBoundingClientRect().left;
    const right = left + body.clientWidth;
    const rect = box.getBoundingClientRect();
    if (rect.right > right) body.scrollLeft += Math.min(rect.right - right, rect.left - left);
    else if (rect.left < left) body.scrollLeft -= left - rect.left;
}

/** 行ごとセルが消えた時、フォーカスを表の本体へ預ける（打った文字は本体が受けて知らせる） */
function parkFocus(grid: HTMLElement | null) {
    if (grid?.isConnected && document.activeElement === document.body) {
        grid.focus({ preventScroll: true });
    }
}

// 1 回目のクリックで見えるものが変わると（プロパティ欄が開く、スクロールで行が動く）、
// 同じ位置の 2 回目は別の要素に当たる。マウスを動かしていなければ最初のセルへのダブルクリック
// として受ける。ゆっくりした操作も含むので Windows の既定（500ms）より長く取る。
// 描画で止まっても判定がずれないように、タイマーでなくイベントの時刻の差で見る
const SECOND_CLICK_MS = 1500;
const SECOND_CLICK_PX = 4;
const SWALLOW_MS = 500;

type CellMode = 'display' | 'select' | 'edit';

export const EditableCell: React.FC<EditableCellProps> = ({
    value: initialValue,
    row,
    column,
    updateData,
    onPasteMatrix,
    editable = true,
    type = 'text',
    placeholder,
}) => {
    const displayText = initialValue === null || initialValue === undefined ? '' : String(initialValue);

    const [mode, setModeState] = useState<CellMode>('display');
    const [draft, setDraftState] = useState('');
    const [invalid, setInvalid] = useState(false);
    const inputRef = useRef<HTMLInputElement>(null);

    // イベントの順序（確定→blur、unmount）に左右されないように ref でも持つ
    const modeRef = useRef<CellMode>('display');
    const draftRef = useRef('');
    const originRef = useRef(displayText);       // 編集を始めた時の表示の文字列
    const entryRef = useRef<'typed' | 'explicit'>('typed');
    const disarmSecondClickRef = useRef<(() => void) | null>(null);
    const gridRef = useRef<HTMLElement | null>(null);
    const displayTextRef = useRef(displayText);
    displayTextRef.current = displayText;

    const setMode = useCallback((next: CellMode) => {
        modeRef.current = next;
        setModeState(next);
    }, []);
    const setDraft = useCallback((next: string) => {
        draftRef.current = next;
        setDraftState(next);
    }, []);

    // 選択状態になったら実際の入力欄へフォーカスして全選択する
    useLayoutEffect(() => {
        if (mode !== 'select') return;
        const input = inputRef.current;
        if (!input) return;
        gridRef.current = input.closest<HTMLElement>(GRID_SELECTOR);
        input.focus({ preventScroll: true });
        input.select();
    }, [mode, displayText]);

    // 表示の文字より入力欄の方が広い。Tab や矢印で右端の列へ移った時、ブラウザは表示の文字が
    // 見える分しか動かさず、入力欄が隠れたまま打つことになる（1366 の Z 列で見える幅 2px）
    useLayoutEffect(() => {
        if (mode !== 'select') return;
        const input = inputRef.current;
        const body = input?.closest<HTMLElement>(GRID_SELECTOR);
        const box = input?.closest(CELL_SELECTOR);
        if (body && box) revealCellHorizontally(body, box);
    }, [mode]);

    // 並べ替えで行の DOM が動くとフォーカスだけ外れる（React は描画中の blur を届けない）。
    // 選択中・編集中のセルはフォーカスを持っているはずなので戻す。打った文字を失わせない
    useLayoutEffect(() => {
        if (modeRef.current === 'display') return;
        const input = inputRef.current;
        if (input && document.activeElement === document.body) {
            input.focus({ preventScroll: true });
        }
    });

    useEffect(() => () => {
        disarmSecondClickRef.current?.();
        // 編集中の行が消えた（行の削除・絞り込み・階の切替）。保存はできないので無言にしない
        if (modeRef.current === 'edit' && draftRef.current !== originRef.current) {
            toast.warning(`編集中の行が表示されなくなったため「${draftRef.current}」は保存していません`);
        }
        // フォーカスのあるセルごと行が消えると BODY に落ち、続けて打った文字がどこにも届かない。
        // 外へ移った後（マウスで別の場所を押した等）は display になっているのでここへ来ない
        if (modeRef.current !== 'display') {
            const grid = gridRef.current;
            setTimeout(() => parkFocus(grid), 0);
        }
    }, []);

    // 編集中に行がロック・削除された
    useEffect(() => {
        if (editable || modeRef.current === 'display') return;
        if (modeRef.current === 'edit' && draftRef.current !== originRef.current) {
            toast.warning(`この行は編集できなくなったため「${draftRef.current}」は保存していません`);
        }
        setInvalid(false);
        setMode('display');
    }, [editable, setMode]);

    /**
     * 確定する。ok:false は拒否（保存していない）。値は呼び出し側が入力欄の DOM から渡す。
     * leaving は別の場所へ移る時で、編集を続けられない。notified は理由を伝え済みの印。
     */
    const commit = (text: string, leaving = false): { ok: boolean; rowId?: string; notified?: boolean } => {
        const current = displayTextRef.current;
        if (text === originRef.current || text === current) return { ok: true };
        // 未入力のまま確定しても何も保存しない
        if (originRef.current === '' && text.trim() === '') return { ok: true };
        // 打ち始めてから確定までの間に、この項目の保存値が変わった（他の人の保存など）。
        // そのまま送ると、見ていない値を確認なしで上書きする。今の値を伝えて止め、
        // もう一度確定した時は、今の値を見た上での変更として保存する
        if (current !== originRef.current) {
            const shown = current === '' ? '未入力' : current;
            if (leaving) {
                toast.warning(`入力中に他の変更が届いたため「${text}」は保存していません（今の値 ${shown}）`);
            } else {
                originRef.current = current;
                toast.warning(`入力中に他の変更が届きました（今の値 ${shown}）。「${text}」で保存するならもう一度確定し、やめるなら Esc を押してください`);
            }
            return { ok: false, notified: true };
        }
        const result = updateData(row.id, column.id, text) || {};
        return { ok: result.ok !== false, rowId: result.rowId };
    };

    const startEdit = (input: HTMLInputElement, entry: 'typed' | 'explicit', text: string) => {
        originRef.current = displayTextRef.current;
        entryRef.current = entry;
        setDraft(text);
        setInvalid(false);
        setMode('edit');
        if (entry === 'explicit') input.select();
    };

    const backToSelect = () => {
        setInvalid(false);
        setMode('select');
    };

    /**
     * 確定の描画が終わった後、フォーカスが行ごと消えていたら移動先を引き直す。
     * 引けない時（絞り込みから外れた等）は隣の行へは移さない。続けて打った値が
     * **別の部材へ** 保存されるので、移動していないことを知らせて表の本体へ預ける。
     */
    const settleAfterCommit = (grid: HTMLElement | null, rowId: string | null, colIndex: number) => {
        setTimeout(() => {
            if (document.activeElement !== document.body || !grid?.isConnected) return;
            const again = rowId === null ? null : findCellAt(grid, rowId, colIndex);
            if (again) {
                again.focus({ preventScroll: true });
                return;
            }
            parkFocus(grid);
            toast.warning('確定した行が表示から外れたため、次のセルへ移動していません。続けて入力するセルを選んでください');
        }, 0);
    };

    /** (dr, dc) の隣へ移る。移動先は確定の前に決める（確定で行が動いても迷わないように） */
    const moveFrom = (input: HTMLInputElement, dr: number, dc: number, text?: string): void => {
        const target = findTargetCell(input, dr, dc);
        const aim = cellPosition(target ?? input);
        const grid = input.closest<HTMLElement>(GRID_SELECTOR);
        let committedRowId: string | undefined;
        if (text !== undefined) {
            const result = commit(text);
            if (!result.ok) {
                setInvalid(true);
                return;
            }
            committedRowId = result.rowId;
        }
        setInvalid(false);
        // blur より先に状態を変える（blur で二重に確定しない）
        modeRef.current = 'select';
        if (target) {
            target.focus();
        } else {
            setModeState('select');
            // スクロールで離れた行に居る時は、確定した行を見える位置へ戻す
            input.scrollIntoView?.({ block: 'nearest' });
        }
        if (text !== undefined && aim) {
            // 同じ行の中の移動なら、確定で変わった後の行の id で探す
            const rowId = aim.rowId === row.id ? (committedRowId ?? row.id) : aim.rowId;
            settleAfterCommit(grid, rowId, aim.colIndex);
        }
    };

    const onInputKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
        // 日本語入力の変換中は何もしない。2 つとも必要
        // （Chromium の最初の keydown は isComposing=false かつ keyCode=229）
        const native = e.nativeEvent;
        if (native.isComposing || native.keyCode === 229) return;

        const input = e.currentTarget;
        const shift = e.shiftKey;

        if (modeRef.current === 'select') {
            switch (e.key) {
                case 'Enter': e.preventDefault(); moveFrom(input, shift ? -1 : 1, 0); return;
                case 'Tab': e.preventDefault(); moveFrom(input, 0, shift ? -1 : 1); return;
                case 'ArrowUp': e.preventDefault(); moveFrom(input, -1, 0); return;
                case 'ArrowDown': e.preventDefault(); moveFrom(input, 1, 0); return;
                case 'ArrowLeft': e.preventDefault(); moveFrom(input, 0, -1); return;
                case 'ArrowRight': e.preventDefault(); moveFrom(input, 0, 1); return;
                case 'F2': e.preventDefault(); startEdit(input, 'explicit', displayText); return;
                case 'Delete': e.preventDefault(); return;   // 誤消去を防ぐ（Excel と違う点。空にするのは Backspace）
                case 'Home':
                case 'End': e.preventDefault(); return;      // 全選択を崩さない（崩れると次の打鍵が今の値につながる）
                default:
                    // 選択中の打鍵は必ず全体の置き換え。ブラウザが打つ前に全選択を確かめる
                    if (e.key.length === 1 && !e.ctrlKey && !e.metaKey && !e.altKey) input.select();
                    return;
            }
        }

        // 編集中
        switch (e.key) {
            case 'Enter': e.preventDefault(); moveFrom(input, shift ? -1 : 1, 0, input.value); return;
            case 'Tab': e.preventDefault(); moveFrom(input, 0, shift ? -1 : 1, input.value); return;
            case 'Escape': e.preventDefault(); backToSelect(); return;
            case 'ArrowUp':
            case 'ArrowDown':
            case 'ArrowLeft':
            case 'ArrowRight':
                // 打鍵で始めた編集は Excel の入力モード＝矢印で確定して移動。
                // F2・ダブルクリックは編集モード＝矢印はカーソル移動
                if (entryRef.current === 'typed') {
                    e.preventDefault();
                    const dr = e.key === 'ArrowUp' ? -1 : e.key === 'ArrowDown' ? 1 : 0;
                    const dc = e.key === 'ArrowLeft' ? -1 : e.key === 'ArrowRight' ? 1 : 0;
                    moveFrom(input, dr, dc, input.value);
                }
                return;
            default:
                // 編集中の Ctrl+Z は入力欄の取り消し。他の部材の取り消しへ行かせない
                if ((e.ctrlKey || e.metaKey) && (e.key === 'z' || e.key === 'Z' || e.key === 'y' || e.key === 'Y')) {
                    e.stopPropagation();
                }
        }
    };

    const onInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
        if (modeRef.current === 'select') {
            startEdit(e.currentTarget, 'typed', e.target.value);
            return;
        }
        setDraft(e.target.value);
        setInvalid(false);
    };

    // 今の値と同じ文字を打つと change は出ない（値が変わらないため）。選択のままキャレットだけ
    // 残ると、Esc の後の打鍵が今の値につながる（6 → Esc → 7 で 67）。input は値が同じでも出る
    const onInput = (e: React.FormEvent<HTMLInputElement>) => {
        if (modeRef.current === 'select') startEdit(e.currentTarget, 'typed', e.currentTarget.value);
    };

    const onCompositionStart = (e: React.CompositionEvent<HTMLInputElement>) => {
        // 全選択のまま変換を始める。select() は呼ばない（変換中の文字を選択し直してしまう）
        if (modeRef.current === 'select') startEdit(e.currentTarget, 'typed', displayText);
    };

    const onInputBlur = (e: React.FocusEvent<HTMLInputElement>) => {
        // 別の窓へ移っただけ（Alt+Tab 等）。戻れば同じ入力欄で続けられるので何もしない
        if (document.activeElement === e.currentTarget) return;
        if (modeRef.current === 'edit') {
            const result = commit(e.currentTarget.value, true);
            if (!result.ok && !result.notified) toast.warning('値を保存していません。元の値に戻しました');
        }
        // フォーカスは奪い返さない。移った先の操作を優先する
        setInvalid(false);
        setMode('display');
    };

    /**
     * 1 回目のクリックの後、マウスを動かさずに押した 2 回目は、当たった先が別の要素でも
     * 最初のセルのものとして受ける（表の右端のセルにプロパティ欄が重なる時など）。
     * 別の部材のセルに当たったまま打つと、そちらへ保存されてしまう。
     * マウスの移動・ホイール・キー操作の後は人が次の操作へ移ったものとして手を引く。
     */
    const armSecondClick = (x: number, y: number, clickedAt: number) => {
        disarmSecondClickRef.current?.();
        const away = (ev: MouseEvent) =>
            Math.abs(ev.clientX - x) > SECOND_CLICK_PX || Math.abs(ev.clientY - y) > SECOND_CLICK_PX;
        const onDown = (ev: MouseEvent) => {
            disarmSecondClickRef.current?.();
            const input = inputRef.current;
            if (!input || modeRef.current !== 'select' || ev.target === input) return;
            if (ev.button !== 0 || away(ev) || ev.timeStamp - clickedAt > SECOND_CLICK_MS) return;
            ev.preventDefault();
            ev.stopPropagation();
            swallowClicks();
            startEdit(input, 'explicit', displayTextRef.current);
        };
        const stop = new AbortController();
        const options = { capture: true, signal: stop.signal };
        window.addEventListener('mousedown', onDown, options);
        window.addEventListener('mousemove', ev => { if (away(ev)) disarmSecondClickRef.current?.(); }, options);
        window.addEventListener('wheel', () => disarmSecondClickRef.current?.(), options);
        window.addEventListener('keydown', () => disarmSecondClickRef.current?.(), options);
        disarmSecondClickRef.current = () => {
            stop.abort();
            disarmSecondClickRef.current = null;
        };
    };
    const onDisplayMouseDown = (e: React.MouseEvent<HTMLDivElement>) => {
        // 既定動作に任せるとテキスト選択が始まる。フォーカスは click で移す。
        // ここで入力欄へ替えると押した要素が消えて click が出ず、行の選択が働かなくなる
        e.preventDefault();
    };

    const onDisplayClick = (e: React.MouseEvent<HTMLDivElement>) => {
        armSecondClick(e.clientX, e.clientY, e.timeStamp);
        e.currentTarget.focus({ preventScroll: true });
    };

    const onInputMouseDown = (e: React.MouseEvent<HTMLInputElement>) => {
        // 選択中はキャレットを置かず全選択を保つ。編集中は既定動作（カーソル移動）
        if (modeRef.current === 'select') e.preventDefault();
    };

    const onInputDoubleClick = (e: React.MouseEvent<HTMLInputElement>) => {
        if (modeRef.current === 'select') startEdit(e.currentTarget, 'explicit', displayText);
    };

    const pasteMatrix = (text: string) => {
        const matrix = parsePasteMatrix(text);
        if (matrix.length === 0) return;
        // DOM は辿らない。起点（行・列）と表だけを渡し、
        // 適用先の解決は行データの配列を持っている親に任せる
        onPasteMatrix({ rowId: row.id, columnId: column.id }, matrix);
    };

    const onInputPaste = (e: React.ClipboardEvent<HTMLInputElement>) => {
        const text = e.clipboardData.getData('text/plain');
        if (!text) return;
        if (modeRef.current === 'edit' && !/[\t\n]/.test(text.trim())) return;   // 1 値は入力欄への挿入
        e.preventDefault();
        if (modeRef.current === 'edit') backToSelect();   // 表の貼り付けは編集中の値より優先
        pasteMatrix(text);
    };

    const copyDisplayText = (e: React.ClipboardEvent) => {
        e.preventDefault();
        e.clipboardData.setData('text/plain', displayText);
    };

    if (!editable) {
        return displayText === '' && placeholder
            ? <span className="editable-cell-placeholder">{placeholder}</span>
            : <span>{displayText}</span>;
    }

    if (mode !== 'display') {
        return (
            <input
                ref={inputRef}
                data-editable-cell
                data-mode={mode}
                value={mode === 'edit' ? draft : displayText}
                onInput={onInput}
                onChange={onInputChange}
                onBlur={onInputBlur}
                onKeyDown={onInputKeyDown}
                onMouseDown={onInputMouseDown}
                onDoubleClick={onInputDoubleClick}
                onCompositionStart={onCompositionStart}
                onPaste={onInputPaste}
                onCopy={mode === 'select' ? copyDisplayText : undefined}
                onCut={mode === 'select' ? copyDisplayText : undefined}
                type="text"
                inputMode={type === 'number' ? 'decimal' : undefined}
                autoComplete="off"
                spellCheck={false}
                placeholder={placeholder}
                aria-invalid={invalid || undefined}
                title="値を編集"
                className="editable-cell-input"
            />
        );
    }

    return (
        <div
            data-editable-cell
            tabIndex={0}
            className="editable-cell outline-none"
            onFocus={() => {
                originRef.current = displayText;
                setMode('select');
            }}
            onMouseDown={onDisplayMouseDown}
            onClick={onDisplayClick}
            onPaste={e => {
                const text = e.clipboardData.getData('text/plain');
                if (!text) return;
                e.preventDefault();
                pasteMatrix(text);
            }}
            onCopy={copyDisplayText}
            title="クリックで選択 / 打鍵で置き換え / F2・ダブルクリックで編集 / Enter で下へ / 矢印キーで移動 / Excel貼り付け対応"
        >
            {displayText === '' && placeholder
                ? <span className="editable-cell-placeholder">{placeholder}</span>
                : displayText}
        </div>
    );
};

/** 横取りした 2 回目のクリックを、当たった先の要素へ届けない（click と dblclick を 1 回ずつ） */
function swallowClicks() {
    const stop = (ev: Event) => {
        ev.stopPropagation();
        ev.preventDefault();
        window.removeEventListener(ev.type, stop, true);
    };
    window.addEventListener('click', stop, true);
    window.addEventListener('dblclick', stop, true);
    setTimeout(() => {
        window.removeEventListener('click', stop, true);
        window.removeEventListener('dblclick', stop, true);
    }, SWALLOW_MS);
}
