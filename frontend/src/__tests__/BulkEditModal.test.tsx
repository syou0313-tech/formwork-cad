/**
 * 一括編集の「側面の区分・底面の区分」（面ごとの型枠の区分・2026-11-11）
 *
 * 固定する仕様:
 *   - 選択肢は「変更しない」→「指定なし（決まり・既定に従う）」→ 案件の区分の一覧
 *   - 「変更しない」のままの面は送らない。「指定なし」は null を送る（指定を外す）
 *   - これまでの項目（寸法・仕上げ・部位・底面型枠）の送り方は変えない
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ get: vi.fn() }));

vi.mock('sonner', () => ({ toast: { error: vi.fn(), success: vi.fn(), warning: vi.fn(), info: vi.fn() } }));
vi.mock('@/services/api', () => ({ faceClassesApi: { get: mocks.get } }));

import { BulkEditModal } from '@/components/spreadsheet/BulkEditModal';
import { useFaceClassesStore } from '@/features/face-classes/useFaceClasses';

const CLASSES = [
    { code: 'NORMAL', name: '普通型枠', total: 'conventional', builtin: true, members: { side: 0, bottom: 0 }, rules: 0 },
    { code: 'EXPOSED', name: '打放型枠', total: 'conventional', builtin: true, members: { side: 0, bottom: 0 }, rules: 0 },
    { code: 'FERRO_DECK', name: 'フェローデッキ', total: 'separate', builtin: false, members: { side: 0, bottom: 0 }, rules: 0 },
];

const onApply = vi.fn();
const onClose = vi.fn();
const select = (label: string) => screen.getByLabelText(label) as HTMLSelectElement;
const optionTexts = (label: string) => Array.from(select(label).options).map(option => option.textContent);

async function open(projectId: string | null = 'p1') {
    render(<BulkEditModal selectedCount={3} projectId={projectId} onApply={onApply} onClose={onClose} />);
    if (projectId) await waitFor(() => expect(select('側面の区分').options).toHaveLength(5));
}

beforeEach(() => {
    vi.clearAllMocks();
    useFaceClassesStore.setState({ projectId: null, status: 'idle', classes: [] });
    mocks.get.mockResolvedValue({ classes: CLASSES });
});

describe('一括編集の側面の区分・底面の区分', () => {
    it('変更しない・指定なしの後ろに、案件の区分の一覧を並べる', async () => {
        await open();
        expect(mocks.get).toHaveBeenCalledWith('p1');
        for (const label of ['側面の区分', '底面の区分']) {
            expect(optionTexts(label)).toEqual([
                '変更しない', '指定なし（決まり・既定に従う）', '普通型枠', '打放型枠', 'フェローデッキ',
            ]);
            expect(select(label).value).toBe('');
        }
    });

    it('選んだ面だけを送る（変更しないのままの面は送らない）', async () => {
        await open();
        fireEvent.change(select('底面の区分'), { target: { value: 'FERRO_DECK' } });
        fireEvent.click(screen.getByRole('button', { name: '適用' }));
        expect(onApply).toHaveBeenCalledTimes(1);
        expect(onApply).toHaveBeenCalledWith({ bottom_class: 'FERRO_DECK' });
        expect(Object.keys(onApply.mock.calls[0][0])).toEqual(['bottom_class']);
    });

    it('「指定なし」は null を送る（部材の指定を外して、決まり・既定に戻す）', async () => {
        await open();
        fireEvent.change(select('側面の区分'), { target: { value: select('側面の区分').options[1].value } });
        fireEvent.change(select('底面の区分'), { target: { value: 'NORMAL' } });
        fireEvent.click(screen.getByRole('button', { name: '適用' }));
        expect(onApply).toHaveBeenCalledWith({ side_class: null, bottom_class: 'NORMAL' });
        expect('side_class' in onApply.mock.calls[0][0]).toBe(true);
    });

    it('区分を選ばなければ、これまでの項目だけを今までどおり送る', async () => {
        await open();
        // 寸法の欄は 幅・高さ・奥行 の順（最初が幅）
        fireEvent.change(screen.getAllByPlaceholderText('変更しない')[0], { target: { value: '0.9' } });
        fireEvent.click(screen.getByRole('button', { name: '適用' }));
        expect(onApply).toHaveBeenCalledWith({ width: 0.9 });
        expect(Object.keys(onApply.mock.calls[0][0])).toEqual(['width']);
    });

    it('何も変えずに適用すると、何も送らずに閉じる', async () => {
        await open();
        fireEvent.click(screen.getByRole('button', { name: '適用' }));
        expect(onApply).not.toHaveBeenCalled();
        expect(onClose).toHaveBeenCalledTimes(1);
    });

    it('案件が分からない時は一覧を読まず、変更しない・指定なしだけを出す', async () => {
        await open(null);
        expect(mocks.get).not.toHaveBeenCalled();
        expect(optionTexts('底面の区分')).toEqual(['変更しない', '指定なし（決まり・既定に従う）']);
    });

    it('一覧を読み込めなかった時はそう伝え、読み込み直せる', async () => {
        mocks.get.mockRejectedValueOnce(new Error('offline'));
        render(<BulkEditModal selectedCount={3} projectId="p1" onApply={onApply} onClose={onClose} />);
        expect(await screen.findByRole('alert')).toHaveTextContent('型枠の区分の一覧を読み込めませんでした');
        fireEvent.click(screen.getByRole('button', { name: '読み込み直す' }));
        await waitFor(() => expect(select('側面の区分').options).toHaveLength(5));
        expect(screen.queryByRole('alert')).toBeNull();
    });
});
