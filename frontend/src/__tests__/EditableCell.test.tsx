/**
 * 表のセル入力（2026-11-06 B-3）
 *
 * 固定する仕様:
 *   - 打った数字が 1 文字も欠けずに届く（旧実装は 3.5 → 0.5、12 → 2、600 → 00）
 *   - Enter は下、Tab は右、Shift で逆、Esc は破棄。編集開始は F2 かダブルクリック
 *   - 再描画されても編集中の値は残る。拒否された値は編集を続ける
 *   - 日本語入力の変換中のキーで確定も移動もしない
 *
 * 期待値はすべて手書き。製品のコードから導かない。
 */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, createEvent } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

vi.mock('sonner', () => ({
    toast: { info: vi.fn(), success: vi.fn(), error: vi.fn(), warning: vi.fn() },
}));

import { toast } from 'sonner';
import { EditableCell, revealCellHorizontally } from '@/components/EditableCell';

type Values = Array<Record<string, string | number | null | undefined>>;
const COLUMNS = ['a', 'b', 'c'];
const defaultValues = (): Values => [
    { a: 1, b: 2, c: 3 },
    { a: 4, b: 0.123, c: 6 },
    { a: 7, b: 8, c: 9 },
];

const updateData = vi.fn(() => ({ ok: true } as { ok?: boolean }));
const onPasteMatrix = vi.fn();

const Grid = ({
    values = defaultValues(),
    type = 'number',
    locked = [] as string[],
    placeholder,
}: { values?: Values; type?: 'text' | 'number'; locked?: string[]; placeholder?: string }) => (
    <div>
        {values.map((row, r) => (
            <div key={r} data-ss-row data-index={r} data-testid={`row${r}`}>
                {COLUMNS.map(c => (
                    <div key={c} data-ss-cell data-testid={`cell-${r}-${c}`}>
                        <EditableCell
                            value={row[c] as string | number | undefined}
                            row={{ id: `r${r}` }}
                            column={{ id: c }}
                            updateData={updateData}
                            onPasteMatrix={onPasteMatrix}
                            type={type}
                            editable={!locked.includes(`${r}-${c}`)}
                            placeholder={placeholder}
                        />
                    </div>
                ))}
            </div>
        ))}
    </div>
);

const cellOf = (r: number, c: string) =>
    document.querySelector(`[data-testid="cell-${r}-${c}"] [data-editable-cell]`) as HTMLElement;
const active = () => document.activeElement as HTMLInputElement;
const inCell = (r: number, c: string) =>
    document.querySelector(`[data-testid="cell-${r}-${c}"]`)!.contains(document.activeElement);

beforeEach(() => {
    vi.clearAllMocks();
    updateData.mockImplementation(() => ({ ok: true }));
});

afterEach(() => {
    document.body.innerHTML = '';
});

/** 1 文字ずつ打って、毎回の入力欄の中身を集める */
const typeEach = async (user: ReturnType<typeof userEvent.setup>, text: string) => {
    const seen: string[] = [];
    for (const ch of text) {
        await user.keyboard(ch);
        seen.push(active().value);
    }
    return seen;
};

describe('1 文字ずつ打っても先頭が消えない', () => {
    // [打つ文字列, 各段階の入力欄の値（手書き）]
    const cases: Array<[string, string[]]> = [
        ['3.5', ['3', '3.', '3.5']],
        ['12', ['1', '12']],
        ['1.2', ['1', '1.', '1.2']],
        ['G12', ['G', 'G1', 'G12']],
        ['600', ['6', '60', '600']],
        ['0.6', ['0', '0.', '0.6']],
    ];
    // 監査で再現した 4 通りの始め方。どれも中央のセル（2 行目の b 列）に居る状態を作る
    const starts: Array<[string, (u: ReturnType<typeof userEvent.setup>) => Promise<void>]> = [
        ['クリック', async u => { await u.click(cellOf(1, 'b')); }],
        ['矢印の後', async u => { await u.click(cellOf(0, 'b')); await u.keyboard('{ArrowDown}'); }],
        ['Tab の後', async u => { await u.click(cellOf(1, 'a')); await u.keyboard('{Tab}'); }],
        ['Enter 移動の後', async u => { await u.click(cellOf(0, 'b')); await u.keyboard('{Enter}'); }],
    ];

    for (const [startName, start] of starts) {
        for (const [text, expected] of cases) {
            it(`${startName}: ${text} を 1 文字ずつ打つ`, async () => {
                const user = userEvent.setup();
                render(<Grid type="text" />);
                await start(user);
                expect(inCell(1, 'b')).toBe(true);
                expect(await typeEach(user, text)).toEqual(expected);
                await user.keyboard('{Enter}');
                expect(updateData).toHaveBeenCalledTimes(1);
                expect(updateData).toHaveBeenCalledWith('r1', 'b', text);
            });
        }
    }
});

describe('全選択と破棄', () => {
    it('F2 で全体が選択され、次の打鍵で全体が置き換わる', async () => {
        const user = userEvent.setup();
        render(<Grid />);
        await user.click(cellOf(1, 'b'));
        await user.keyboard('{F2}');
        expect(active().getAttribute('data-mode')).toBe('edit');
        expect(active().selectionStart).toBe(0);
        expect(active().selectionEnd).toBe('0.123'.length);
        await user.keyboard('9');
        expect(active().value).toBe('9');
    });

    it('ダブルクリックで全体が選択され、次の打鍵で全体が置き換わる', async () => {
        const user = userEvent.setup();
        render(<Grid />);
        await user.click(cellOf(1, 'b'));
        fireEvent.doubleClick(active());
        expect(active().getAttribute('data-mode')).toBe('edit');
        expect(active().selectionStart).toBe(0);
        expect(active().selectionEnd).toBe('0.123'.length);
        await user.keyboard('9');
        expect(active().value).toBe('9');
    });

    it('Esc で破棄すると保存せず元の値へ戻る', async () => {
        const user = userEvent.setup();
        render(<Grid />);
        await user.click(cellOf(1, 'b'));
        await user.keyboard('55{Escape}');
        expect(updateData).not.toHaveBeenCalled();
        expect(active().value).toBe('0.123');
        expect(active().getAttribute('data-mode')).toBe('select');
    });

    it('F2 して何も変えず Enter しても保存しない（0.123 の表示で実値を潰さない）', async () => {
        const user = userEvent.setup();
        render(<Grid />);
        await user.click(cellOf(1, 'b'));
        await user.keyboard('{F2}{Enter}');
        expect(updateData).not.toHaveBeenCalled();
    });

    it('Backspace で空にして Enter すると空文字が届く（拒否は表の側で判定）', async () => {
        const user = userEvent.setup();
        render(<Grid />);
        await user.click(cellOf(1, 'b'));
        await user.keyboard('{Backspace}{Enter}');
        expect(updateData).toHaveBeenCalledWith('r1', 'b', '');
    });

    it('Delete は値を変えない', async () => {
        const user = userEvent.setup();
        render(<Grid />);
        await user.click(cellOf(1, 'b'));
        await user.keyboard('{Delete}');
        expect(active().value).toBe('0.123');
        expect(active().getAttribute('data-mode')).toBe('select');
    });

    // 今の値と同じ文字を打つと change が出ない。選択のままキャレットだけ残ると、
    // 次の文字が今の値につながる（6 → Esc → 7 で 67）
    it('今の値と同じ文字を打っても編集に入り、Esc で全選択へ戻って次の打鍵は置き換えになる', async () => {
        const user = userEvent.setup();
        render(<Grid values={[{ a: 1, b: 6, c: 3 }]} />);
        await user.click(cellOf(0, 'b'));
        await user.keyboard('6');
        expect(active().getAttribute('data-mode')).toBe('edit');
        await user.keyboard('{Escape}');
        expect(active().getAttribute('data-mode')).toBe('select');
        expect(active().selectionStart).toBe(0);
        expect(active().selectionEnd).toBe(1);
        await user.keyboard('7');
        expect(active().value).toBe('7');
        await user.keyboard('{Enter}');
        expect(updateData).toHaveBeenCalledTimes(1);
        expect(updateData).toHaveBeenCalledWith('r0', 'b', '7');
    });

    it('今の値と同じ文字に続けて打つとつながる（6 の上で 67）', async () => {
        const user = userEvent.setup();
        render(<Grid values={[{ a: 1, b: 6, c: 3 }]} />);
        await user.click(cellOf(0, 'b'));
        await user.keyboard('67{Enter}');
        expect(updateData).toHaveBeenCalledTimes(1);
        expect(updateData).toHaveBeenCalledWith('r0', 'b', '67');
    });

    it('今の値と同じ文字だけ打って Enter しても保存しない', async () => {
        const user = userEvent.setup();
        render(<Grid values={[{ a: 1, b: 6, c: 3 }]} />);
        await user.click(cellOf(0, 'b'));
        await user.keyboard('6{Enter}');
        expect(updateData).not.toHaveBeenCalled();
    });

    for (const key of ['{End}', '{Home}']) {
        it(`選択中に ${key} を押しても全選択のままで、次の打鍵は全体の置き換えになる（0.35 や 50.3 にしない）`, async () => {
            const user = userEvent.setup();
            render(<Grid values={[{ a: 1, b: 0.3, c: 3 }]} />);
            await user.click(cellOf(0, 'b'));
            await user.keyboard(key);
            expect(active().getAttribute('data-mode')).toBe('select');
            expect(active().selectionStart).toBe(0);
            expect(active().selectionEnd).toBe(3);
            await user.keyboard('5{Enter}');
            expect(updateData).toHaveBeenCalledWith('r0', 'b', '5');
        });
    }

    it('選択中に選択範囲が崩れていても、打鍵は全体の置き換えになる', async () => {
        const user = userEvent.setup();
        render(<Grid values={[{ a: 1, b: 0.3, c: 3 }]} />);
        await user.click(cellOf(0, 'b'));
        act(() => { active().setSelectionRange(3, 3); });
        await user.keyboard('5');
        expect(active().value).toBe('5');
    });

    it('編集中の Home と End はカーソル移動のまま', async () => {
        const user = userEvent.setup();
        render(<Grid values={[{ a: 1, b: 0.3, c: 3 }]} />);
        await user.click(cellOf(0, 'b'));
        await user.keyboard('{F2}{End}5');
        expect(active().value).toBe('0.35');
    });
});

describe('横に隠れたセルを見える位置へ動かす', () => {
    // 表の本体は 左端 100・幅 400（右端 500）とする
    const makeBody = (scrollLeft: number) => ({
        getBoundingClientRect: () => ({ left: 100 }),
        clientWidth: 400,
        scrollLeft,
    }) as unknown as HTMLElement;
    const makeBox = (left: number, right: number) => ({
        getBoundingClientRect: () => ({ left, right }),
    }) as unknown as Element;

    it('右へはみ出すセルは右端が見えるまで動かす（1366 の Z 列）', () => {
        const body = makeBody(0);
        revealCellHorizontally(body, makeBox(480, 540));
        expect(body.scrollLeft).toBe(40);
    });

    it('左へ隠れたセルは左端が見えるまで戻す', () => {
        const body = makeBody(100);
        revealCellHorizontally(body, makeBox(60, 120));
        expect(body.scrollLeft).toBe(60);
    });

    it('見えているセルでは動かさない', () => {
        const body = makeBody(30);
        revealCellHorizontally(body, makeBox(200, 300));
        expect(body.scrollLeft).toBe(30);
    });

    it('本体より広いセルは左端を隠さない', () => {
        const body = makeBody(0);
        revealCellHorizontally(body, makeBox(150, 700));
        expect(body.scrollLeft).toBe(50);
    });
});

describe('移動', () => {
    it('Enter は下、Shift+Enter は上、Tab は右、Shift+Tab は左', async () => {
        const user = userEvent.setup();
        render(<Grid />);
        await user.click(cellOf(1, 'b'));
        await user.keyboard('{Enter}');
        expect(inCell(2, 'b')).toBe(true);
        await user.keyboard('{Shift>}{Enter}{/Shift}');
        expect(inCell(1, 'b')).toBe(true);
        await user.keyboard('{Tab}');
        expect(inCell(1, 'c')).toBe(true);
        await user.keyboard('{Shift>}{Tab}{/Shift}');
        expect(inCell(1, 'b')).toBe(true);
    });

    it('打鍵して Enter で確定すると下へ、Tab で確定すると右へ移る', async () => {
        const user = userEvent.setup();
        render(<Grid />);
        await user.click(cellOf(0, 'a'));
        await user.keyboard('5{Enter}');
        expect(updateData).toHaveBeenLastCalledWith('r0', 'a', '5');
        expect(inCell(1, 'a')).toBe(true);
        await user.keyboard('6{Tab}');
        expect(updateData).toHaveBeenLastCalledWith('r1', 'a', '6');
        expect(inCell(1, 'b')).toBe(true);
        expect(active().getAttribute('data-mode')).toBe('select');
    });

    it('編集できないセルは飛ばす', async () => {
        const user = userEvent.setup();
        render(<Grid locked={['1-b']} />);
        await user.click(cellOf(0, 'b'));
        await user.keyboard('{Enter}');
        expect(inCell(2, 'b')).toBe(true);
    });

    it('最終行の Enter は確定して自分のセルに留まる', async () => {
        const user = userEvent.setup();
        render(<Grid />);
        await user.click(cellOf(2, 'a'));
        await user.keyboard('5{Enter}');
        expect(updateData).toHaveBeenCalledWith('r2', 'a', '5');
        expect(inCell(2, 'a')).toBe(true);
        expect(active().getAttribute('data-mode')).toBe('select');
    });

    it('打鍵で始めた編集の矢印は確定して移動、F2 で始めた編集の矢印は移動しない', async () => {
        const user = userEvent.setup();
        render(<Grid />);
        await user.click(cellOf(1, 'a'));
        await user.keyboard('5{ArrowDown}');
        expect(updateData).toHaveBeenLastCalledWith('r1', 'a', '5');
        expect(inCell(2, 'a')).toBe(true);

        updateData.mockClear();
        await user.keyboard('{F2}{ArrowUp}');
        expect(updateData).not.toHaveBeenCalled();
        expect(inCell(2, 'a')).toBe(true);
        expect(active().getAttribute('data-mode')).toBe('edit');
    });

    it('隣の行が描かれていない時は別の遠い行へ飛ばない（仮想スクロールで離れた行）', async () => {
        const user = userEvent.setup();
        render(
            <div>
                {[3, 4, 20].map(i => (
                    <div key={i} data-ss-row data-index={i}>
                        <div data-ss-cell data-testid={`cell-${i}-a`}>
                            <EditableCell
                                value={i} row={{ id: `r${i}` }} column={{ id: 'a' }}
                                updateData={updateData} onPasteMatrix={onPasteMatrix} type="number" />
                        </div>
                    </div>
                ))}
            </div>,
        );
        await user.click(cellOf(20, 'a'));
        await user.keyboard('{Shift>}{Enter}{/Shift}');
        expect(inCell(20, 'a')).toBe(true);
        await user.keyboard('{Enter}');
        expect(inCell(20, 'a')).toBe(true);
    });
});

describe('再描画の間も編集中の値が残る', () => {
    // 打ち始めた後に届いた他の人の値を、確認なしで上書きしない
    const changedWhileTyping = async (user: ReturnType<typeof userEvent.setup>) => {
        const { rerender } = render(<Grid />);
        await user.click(cellOf(1, 'b'));
        await user.keyboard('1.2');
        const input = active();
        const changed = defaultValues();
        changed[1].b = 9.99;
        rerender(<Grid values={changed} />);
        return input;
    };

    it('編集中に元の値が変わっても入力欄は同じ要素のまま打った値を保つ', async () => {
        const user = userEvent.setup();
        const input = await changedWhileTyping(user);
        expect(active()).toBe(input);
        expect(input.value).toBe('1.2');
    });

    it('編集中に元の値が変わると、1 回目の確定は今の値を伝えて止まり、2 回目で保存する', async () => {
        const user = userEvent.setup();
        await changedWhileTyping(user);
        await user.keyboard('3{Enter}');
        expect(updateData).not.toHaveBeenCalled();
        expect(active().getAttribute('data-mode')).toBe('edit');
        expect(active().getAttribute('aria-invalid')).toBe('true');
        expect(inCell(1, 'b')).toBe(true);
        expect(vi.mocked(toast.warning).mock.calls.at(-1)?.[0]).toContain('9.99');
        await user.keyboard('{Enter}');
        expect(updateData).toHaveBeenCalledTimes(1);
        expect(updateData).toHaveBeenCalledWith('r1', 'b', '1.23');
    });

    it('編集中に元の値が変わった後の Esc は、今の値へ戻して保存しない', async () => {
        const user = userEvent.setup();
        await changedWhileTyping(user);
        await user.keyboard('{Enter}{Escape}');
        expect(updateData).not.toHaveBeenCalled();
        expect(active().value).toBe('9.99');
        expect(active().getAttribute('data-mode')).toBe('select');
    });

    it('編集中に元の値が変わったまま別の場所へ移ると、保存せず打った値と今の値を伝える', async () => {
        const user = userEvent.setup();
        await changedWhileTyping(user);
        await user.click(document.body);
        expect(updateData).not.toHaveBeenCalled();
        expect(toast.warning).toHaveBeenCalledTimes(1);
        const message = vi.mocked(toast.warning).mock.calls[0][0] as string;
        expect(message).toContain('1.2');
        expect(message).toContain('9.99');
        expect(cellOf(1, 'b').textContent).toBe('9.99');
    });

    it('編集中に届いた値と同じ値を打って確定しても、保存も通知もしない', async () => {
        const user = userEvent.setup();
        const { rerender } = render(<Grid />);
        await user.click(cellOf(1, 'b'));
        await user.keyboard('9.9');
        const changed = defaultValues();
        changed[1].b = 9.99;
        rerender(<Grid values={changed} />);
        await user.keyboard('9{Enter}');
        expect(updateData).not.toHaveBeenCalled();
        expect(toast.warning).not.toHaveBeenCalled();
    });

    it('選択中に元の値が変わると表示が更新され、次の打鍵は全体の置き換えになる', async () => {
        const user = userEvent.setup();
        const { rerender } = render(<Grid />);
        await user.click(cellOf(1, 'b'));

        const changed = defaultValues();
        changed[1].b = 9.99;
        rerender(<Grid values={changed} />);
        expect(active().value).toBe('9.99');
        expect(active().selectionStart).toBe(0);
        expect(active().selectionEnd).toBe(4);

        await user.keyboard('1');
        expect(active().value).toBe('1');
    });

    it('表示の値は手元に持たず、元の値から作る（保存の後に手元の値が残らない）', async () => {
        const user = userEvent.setup();
        const { rerender } = render(<Grid />);
        await user.click(cellOf(0, 'a'));
        await user.keyboard('5{Enter}');
        // 親が値を変えないまま描き直すと元の値に戻る（拒否された値を見せ続けない）
        rerender(<Grid />);
        expect(cellOf(0, 'a').textContent).toBe('1');
    });
});

describe('Ctrl+Z の行き先', () => {
    const keydownOnWindow = () => {
        const seen = vi.fn();
        window.addEventListener('keydown', seen);
        return { seen, stop: () => window.removeEventListener('keydown', seen) };
    };

    it('選択中は表全体の取り消しへ届く', async () => {
        const user = userEvent.setup();
        render(<Grid />);
        await user.click(cellOf(1, 'b'));
        const { seen, stop } = keydownOnWindow();
        fireEvent.keyDown(active(), { key: 'z', ctrlKey: true });
        stop();
        expect(seen).toHaveBeenCalledTimes(1);
    });

    it('編集中は入力欄の取り消しに留め、他の部材を戻さない', async () => {
        const user = userEvent.setup();
        render(<Grid />);
        await user.click(cellOf(1, 'b'));
        await user.keyboard('5');
        const { seen, stop } = keydownOnWindow();
        fireEvent.keyDown(active(), { key: 'z', ctrlKey: true });
        fireEvent.keyDown(active(), { key: 'y', ctrlKey: true });
        stop();
        expect(seen).not.toHaveBeenCalled();
    });
});

describe('拒否', () => {
    it('拒否されたら移動せず編集を続け、Esc で元の値へ戻る', async () => {
        updateData.mockImplementation(() => ({ ok: false }));
        const user = userEvent.setup();
        render(<Grid />);
        await user.click(cellOf(1, 'b'));
        await user.keyboard('600{Enter}');
        expect(inCell(1, 'b')).toBe(true);
        expect(active().getAttribute('data-mode')).toBe('edit');
        expect(active().getAttribute('aria-invalid')).toBe('true');
        expect(active().value).toBe('600');

        await user.keyboard('{Escape}');
        expect(active().value).toBe('0.123');
        expect(active().getAttribute('aria-invalid')).not.toBe('true');
        expect(toast.warning).not.toHaveBeenCalled();
    });

    it('拒否された値のまま別の場所へ移ると、元の値に戻して保存していないことを伝える', async () => {
        updateData.mockImplementation(() => ({ ok: false }));
        const user = userEvent.setup();
        render(<Grid />);
        await user.click(cellOf(1, 'b'));
        await user.keyboard('600');
        await user.click(document.body);
        expect(cellOf(1, 'b').textContent).toBe('0.123');
        expect(toast.warning).toHaveBeenCalledTimes(1);
        expect(String(vi.mocked(toast.warning).mock.calls[0][0])).toContain('保存していません');
    });

    it('編集中の値を確定しないまま別の場所へ移ると確定として届く', async () => {
        const user = userEvent.setup();
        render(<Grid />);
        await user.click(cellOf(1, 'b'));
        await user.keyboard('7');
        await user.click(cellOf(0, 'a'));
        expect(updateData).toHaveBeenCalledTimes(1);
        expect(updateData).toHaveBeenCalledWith('r1', 'b', '7');
    });
});

describe('行が消えた時', () => {
    it('編集中の行が消えたら無言にせず、保存していない旨と値を伝える', async () => {
        const user = userEvent.setup();
        const { unmount } = render(<Grid />);
        await user.click(cellOf(1, 'b'));
        await user.keyboard('7.5');
        unmount();
        expect(updateData).not.toHaveBeenCalled();
        expect(toast.warning).toHaveBeenCalledTimes(1);
        expect(String(vi.mocked(toast.warning).mock.calls[0][0])).toContain('7.5');
    });

    it('選択しているだけの行が消えても何も出さない', async () => {
        const user = userEvent.setup();
        const { unmount } = render(<Grid />);
        await user.click(cellOf(1, 'b'));
        unmount();
        expect(toast.warning).not.toHaveBeenCalled();
    });

    it('編集中に行がロックされたら編集を閉じ、保存していない旨を伝える', async () => {
        const user = userEvent.setup();
        const { rerender } = render(<Grid />);
        await user.click(cellOf(1, 'b'));
        await user.keyboard('7.5');
        rerender(<Grid locked={['1-b']} />);
        expect(document.querySelector('[data-testid="cell-1-b"] input')).toBeNull();
        expect(toast.warning).toHaveBeenCalledTimes(1);
        expect(updateData).not.toHaveBeenCalled();
    });
});

describe('未入力（null）を 0 と出さない', () => {
    it('未入力は薄い「未入力」を出し、選択しても 0 にならない', async () => {
        const user = userEvent.setup();
        const values = defaultValues();
        values[1].b = null;
        render(<Grid values={values} placeholder="未入力" />);
        expect(cellOf(1, 'b').textContent).toBe('未入力');
        await user.click(cellOf(1, 'b'));
        expect(active().value).toBe('');
        expect(active().getAttribute('placeholder')).toBe('未入力');
    });

    it('未入力のまま確定しても保存しない', async () => {
        const user = userEvent.setup();
        const values = defaultValues();
        values[1].b = null;
        render(<Grid values={values} placeholder="未入力" />);
        await user.click(cellOf(1, 'b'));
        await user.keyboard('{F2}{Enter}');
        expect(updateData).not.toHaveBeenCalled();
        expect(inCell(2, 'b')).toBe(true);
    });

    it('未入力のセルに打った値は保存する', async () => {
        const user = userEvent.setup();
        const values = defaultValues();
        values[1].b = null;
        render(<Grid values={values} placeholder="未入力" />);
        await user.click(cellOf(1, 'b'));
        await user.keyboard('0.8{Enter}');
        expect(updateData).toHaveBeenCalledWith('r1', 'b', '0.8');
    });

    it('本当の 0 は 0 と出す', () => {
        const values = defaultValues();
        values[1].b = 0;
        render(<Grid values={values} placeholder="未入力" />);
        expect(cellOf(1, 'b').textContent).toBe('0');
    });

    it('編集できない行の未入力も 0 と出さない', () => {
        const values = defaultValues();
        values[1].b = null;
        render(<Grid values={values} placeholder="未入力" locked={['1-b']} />);
        expect(document.querySelector('[data-testid="cell-1-b"]')!.textContent).toBe('未入力');
    });
});

describe('日本語入力（模擬。Windows の実機の代わりにはならない）', () => {
    it('変換が始まると全選択のまま編集へ入り、select() を呼び直さない', async () => {
        const user = userEvent.setup();
        render(<Grid type="text" />);
        await user.click(cellOf(1, 'b'));
        const input = active();
        const spy = vi.spyOn(input, 'select');
        fireEvent.compositionStart(input);
        expect(input.getAttribute('data-mode')).toBe('edit');
        expect(spy).not.toHaveBeenCalled();
    });

    it('変換中の Enter と Process では確定も移動もしない', async () => {
        const user = userEvent.setup();
        render(<Grid type="text" />);
        await user.click(cellOf(1, 'b'));
        const input = active();
        fireEvent.compositionStart(input);
        fireEvent.change(input, { target: { value: 'かしら' } });
        fireEvent.keyDown(input, { key: 'Enter', keyCode: 229, isComposing: true });
        fireEvent.keyDown(input, { key: 'Process', keyCode: 229 });
        fireEvent.keyDown(input, { key: 'Enter', keyCode: 13, isComposing: true });
        expect(updateData).not.toHaveBeenCalled();
        expect(active()).toBe(input);
        expect(input.value).toBe('かしら');

        fireEvent.compositionEnd(input);
        fireEvent.keyDown(input, { key: 'Enter', keyCode: 13 });
        expect(updateData).toHaveBeenCalledWith('r1', 'b', 'かしら');
    });

    it('変換中の Esc は破棄しない', async () => {
        const user = userEvent.setup();
        render(<Grid type="text" />);
        await user.click(cellOf(1, 'b'));
        const input = active();
        fireEvent.compositionStart(input);
        fireEvent.change(input, { target: { value: 'か' } });
        fireEvent.keyDown(input, { key: 'Escape', keyCode: 229, isComposing: true });
        expect(input.value).toBe('か');
        expect(input.getAttribute('data-mode')).toBe('edit');
    });

    it('変換中に元の値が変わっても入力欄の中身を書き換えない', async () => {
        const user = userEvent.setup();
        const { rerender } = render(<Grid type="text" />);
        await user.click(cellOf(1, 'b'));
        const input = active();
        fireEvent.compositionStart(input);
        fireEvent.change(input, { target: { value: 'か' } });
        const changed = defaultValues();
        changed[1].b = 9.99;
        rerender(<Grid type="text" values={changed} />);
        expect(input.value).toBe('か');
    });
});

describe('貼り付けとコピー', () => {
    const paste = (el: Element, text: string) => {
        fireEvent.paste(el, { clipboardData: { getData: () => text } });
    };

    it('選択中に貼ると行列の経路へ渡す（1 値でも）', async () => {
        const user = userEvent.setup();
        render(<Grid />);
        await user.click(cellOf(1, 'b'));
        paste(active(), '0.5\n0.7');
        expect(onPasteMatrix).toHaveBeenCalledWith(
            { rowId: 'r1', columnId: 'b' }, [['0.5'], ['0.7']],
        );
        expect(inCell(1, 'b')).toBe(true);
        expect(active().getAttribute('data-mode')).toBe('select');
    });

    it('編集中に 1 値を貼ると入力欄への挿入に任せる', async () => {
        const user = userEvent.setup();
        render(<Grid />);
        await user.click(cellOf(1, 'b'));
        await user.keyboard('{F2}');
        paste(active(), '0.5');
        expect(onPasteMatrix).not.toHaveBeenCalled();
    });

    it('編集中にタブや改行のある内容を貼ると、編集を捨てて行列の経路へ渡す', async () => {
        const user = userEvent.setup();
        render(<Grid />);
        await user.click(cellOf(1, 'b'));
        await user.keyboard('77');
        paste(active(), '0.5\t0.6');
        expect(onPasteMatrix).toHaveBeenCalledTimes(1);
        expect(updateData).not.toHaveBeenCalled();
        expect(active().getAttribute('data-mode')).toBe('select');
        expect(active().value).toBe('0.123');
    });

    it('選択中のコピーは表示の値を渡す', async () => {
        const user = userEvent.setup();
        render(<Grid />);
        await user.click(cellOf(1, 'b'));
        const setData = vi.fn();
        fireEvent.copy(active(), { clipboardData: { setData } });
        expect(setData).toHaveBeenCalledWith('text/plain', '0.123');
    });

    it('選択中の切り取りは値を消さずコピーだけする', async () => {
        const user = userEvent.setup();
        render(<Grid />);
        await user.click(cellOf(1, 'b'));
        const setData = vi.fn();
        const notPrevented = fireEvent.cut(active(), { clipboardData: { setData } });
        expect(notPrevented).toBe(false);
        expect(setData).toHaveBeenCalledWith('text/plain', '0.123');
        expect(active().value).toBe('0.123');
    });
});

describe('1 回目のクリックで表が動いた時の 2 回目', () => {
    it('同じ位置の 2 回目が別の要素に当たっても、最初のセルの編集へ入り、別の要素へ届かない', async () => {
        render(<Grid />);
        const other = cellOf(0, 'a');
        const otherClick = vi.fn();
        other.addEventListener('click', otherClick);

        const target = cellOf(1, 'b');
        fireEvent.mouseDown(target, { clientX: 100, clientY: 200, button: 0 });
        fireEvent.mouseUp(target, { clientX: 100, clientY: 200, button: 0 });
        fireEvent.click(target, { clientX: 100, clientY: 200, button: 0 });
        expect(inCell(1, 'b')).toBe(true);
        expect(active().getAttribute('data-mode')).toBe('select');

        // 表がずれて、同じ位置に別のセルが来た
        const secondNotPrevented = fireEvent.mouseDown(other, { clientX: 100, clientY: 200, button: 0 });
        fireEvent.mouseUp(other, { clientX: 100, clientY: 200, button: 0 });
        fireEvent.click(other, { clientX: 100, clientY: 200, button: 0 });

        expect(secondNotPrevented).toBe(false);
        expect(inCell(1, 'b')).toBe(true);
        expect(active().getAttribute('data-mode')).toBe('edit');
        expect(otherClick).not.toHaveBeenCalled();
    });

    it('離れた位置のクリックは横取りしない', async () => {
        render(<Grid />);
        const target = cellOf(1, 'b');
        fireEvent.click(target, { clientX: 100, clientY: 200, button: 0 });
        const other = cellOf(0, 'a');
        fireEvent.mouseDown(other, { clientX: 300, clientY: 50, button: 0 });
        fireEvent.click(other, { clientX: 300, clientY: 50, button: 0 });
        expect(inCell(0, 'a')).toBe(true);
        expect(active().getAttribute('data-mode')).toBe('select');
    });

    // 2 回のクリックを時刻つきで送る（描画で止まってもイベントの時刻は人が押した時のまま）
    const clickAt = (el: Element, type: 'click' | 'mouseDown', time: number) => {
        const event = createEvent[type](el, { clientX: 100, clientY: 200, button: 0 });
        Object.defineProperty(event, 'timeStamp', { value: time });
        fireEvent(el, event);
    };

    it('描画で止まってもイベントの時刻の差で判定する（タイマーの遅れに左右されない）', async () => {
        vi.useFakeTimers();
        try {
            render(<Grid />);
            const target = cellOf(1, 'b');
            clickAt(target, 'click', 1000);
            // 主スレッドが止まっている間にタイマーの時間だけが過ぎる
            act(() => { vi.advanceTimersByTime(5000); });
            const other = cellOf(0, 'a');
            clickAt(other, 'mouseDown', 1300);
            fireEvent.click(other, { clientX: 100, clientY: 200, button: 0 });
            expect(inCell(1, 'b')).toBe(true);
            expect(active().getAttribute('data-mode')).toBe('edit');
        } finally {
            vi.useRealTimers();
        }
    });

    it('1.5 秒以内ならゆっくりした 2 回目も受ける', () => {
        render(<Grid />);
        clickAt(cellOf(1, 'b'), 'click', 1000);
        const other = cellOf(0, 'a');
        clickAt(other, 'mouseDown', 2400);
        fireEvent.click(other, { clientX: 100, clientY: 200, button: 0 });
        expect(inCell(1, 'b')).toBe(true);
        expect(active().getAttribute('data-mode')).toBe('edit');
    });

    it('時間が空いた 2 回目は横取りしない', () => {
        render(<Grid />);
        clickAt(cellOf(1, 'b'), 'click', 1000);
        const other = cellOf(0, 'a');
        clickAt(other, 'mouseDown', 2600);
        fireEvent.click(other, { clientX: 100, clientY: 200, button: 0 });
        expect(inCell(0, 'a')).toBe(true);
    });

    it('マウスを動かした後・ホイールの後・キー操作の後の 2 回目は横取りしない', () => {
        const interveners: Array<[string, () => void]> = [
            ['マウス', () => fireEvent.mouseMove(window, { clientX: 130, clientY: 200 })],
            ['ホイール', () => fireEvent.wheel(window, { deltaY: 100 })],
        ];
        for (const [label, intervene] of interveners) {
            const { unmount } = render(<Grid />);
            fireEvent.click(cellOf(1, 'b'), { clientX: 100, clientY: 200, button: 0 });
            intervene();
            const other = cellOf(0, 'a');
            fireEvent.mouseDown(other, { clientX: 100, clientY: 200, button: 0 });
            fireEvent.click(other, { clientX: 100, clientY: 200, button: 0 });
            expect(inCell(0, 'a'), label).toBe(true);
            unmount();
        }
        render(<Grid />);
        fireEvent.click(cellOf(1, 'b'), { clientX: 100, clientY: 200, button: 0 });
        fireEvent.keyDown(active(), { key: 'F2' });
        expect(active().getAttribute('data-mode')).toBe('edit');
        fireEvent.keyDown(active(), { key: 'Escape' });
        const other = cellOf(0, 'a');
        fireEvent.mouseDown(other, { clientX: 100, clientY: 200, button: 0 });
        fireEvent.click(other, { clientX: 100, clientY: 200, button: 0 });
        expect(inCell(0, 'a')).toBe(true);
    });

    it('手が震えた程度の動き（4px 以内）では手を引かない', () => {
        render(<Grid />);
        fireEvent.click(cellOf(1, 'b'), { clientX: 100, clientY: 200, button: 0 });
        fireEvent.mouseMove(window, { clientX: 103, clientY: 198 });
        const other = cellOf(0, 'a');
        fireEvent.mouseDown(other, { clientX: 103, clientY: 198, button: 0 });
        fireEvent.click(other, { clientX: 103, clientY: 198, button: 0 });
        expect(inCell(1, 'b')).toBe(true);
        expect(active().getAttribute('data-mode')).toBe('edit');
    });
});
