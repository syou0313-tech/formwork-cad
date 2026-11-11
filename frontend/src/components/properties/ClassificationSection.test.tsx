/**
 * プロパティ欄の「側面の区分・底面の区分」（面ごとの型枠の区分・2026-11-11）
 *
 * 固定する仕様:
 *   - 選択肢は「指定なし（決まり・既定に従う）」→ 案件の区分の一覧（最初からある 2 つ＋足した区分）
 *   - 選ぶと side_class / bottom_class を既存の保存の道（updateMember）で保存する。指定なしは null
 *   - 今の値が一覧に無い時（読み込みの途中・消された区分）は、指定なしに見せない
 *   - 一覧は案件ごとに 1 回だけ読む。これまでの「仕上げ区分」の選択は残す
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Member } from '@/store/useProjectStore';

const mocks = vi.hoisted(() => ({
    get: vi.fn(),
    updateMember: vi.fn(),
    bumpReadiness: vi.fn(),
}));

vi.mock('@/services/api', () => ({ faceClassesApi: { get: mocks.get } }));
vi.mock('@/store/useProjectStore', () => ({
    useProjectStore: () => ({
        updateMember: mocks.updateMember, bumpReadiness: mocks.bumpReadiness, currentProject: { id: 'p1' },
    }),
}));

import { useFaceClassesStore } from '@/features/face-classes/useFaceClasses';
import { ClassificationSection } from './ClassificationSection';

const CLASSES = [
    { code: 'NORMAL', name: '普通型枠', total: 'conventional', builtin: true, members: { side: 0, bottom: 0 }, rules: 0 },
    { code: 'EXPOSED', name: '打放型枠', total: 'conventional', builtin: true, members: { side: 0, bottom: 0 }, rules: 0 },
    { code: 'FERRO_DECK', name: 'フェローデッキ', total: 'separate', builtin: false, members: { side: 0, bottom: 1 }, rules: 0 },
];
const NONE = '指定なし（決まり・既定に従う）';

const member = (overrides: Partial<Member> = {}) =>
    ({ id: 'm1', name: 'S15', type: 'SLB', width: 4, depth: 3, height: 0.15, ...overrides }) as Member;

const select = (label: string) => screen.getByLabelText(label) as HTMLSelectElement;
const optionTexts = (label: string) => Array.from(select(label).options).map(option => option.textContent);
const loaded = () => waitFor(() => expect(select('側面の区分').options).toHaveLength(4));

beforeEach(() => {
    vi.clearAllMocks();
    useFaceClassesStore.setState({ projectId: null, status: 'idle', classes: [] });
    mocks.get.mockResolvedValue({ classes: CLASSES });
    mocks.updateMember.mockResolvedValue(true);
});

describe('側面の区分・底面の区分', () => {
    it('指定なしの後ろに、案件の区分の一覧を並べる。指定の無い部材は「指定なし」を選んだ状態', async () => {
        render(<ClassificationSection member={member()} />);
        await loaded();
        expect(mocks.get).toHaveBeenCalledWith('p1');
        for (const label of ['側面の区分', '底面の区分']) {
            expect(optionTexts(label)).toEqual([NONE, '普通型枠', '打放型枠', 'フェローデッキ']);
            expect(select(label).value).toBe('');
            expect(select(label).selectedOptions[0].textContent).toBe(NONE);
        }
        // これまでの仕上げ（普通／打放）の選択は残す
        expect(optionTexts('仕上げ区分')).toEqual(['普通型枠', '打放型枠']);
    });

    it('区分を選ぶと、その面の指定だけを保存する', async () => {
        render(<ClassificationSection member={member()} />);
        await loaded();
        fireEvent.change(select('底面の区分'), { target: { value: 'FERRO_DECK' } });
        expect(mocks.updateMember).toHaveBeenLastCalledWith('m1', { bottom_class: 'FERRO_DECK' });
        fireEvent.change(select('側面の区分'), { target: { value: 'EXPOSED' } });
        expect(mocks.updateMember).toHaveBeenLastCalledWith('m1', { side_class: 'EXPOSED' });
        expect(mocks.updateMember).toHaveBeenCalledTimes(2);
        // 区分は面積を変えないので、積算準備は取り直さない
        expect(mocks.bumpReadiness).not.toHaveBeenCalled();
    });

    it('指定のある部材はその区分を見せ、「指定なし」へ戻すと null を保存する', async () => {
        render(<ClassificationSection member={member({ side_class: 'EXPOSED', bottom_class: 'FERRO_DECK' })} />);
        await loaded();
        expect(select('側面の区分').selectedOptions[0].textContent).toBe('打放型枠');
        expect(select('底面の区分').selectedOptions[0].textContent).toBe('フェローデッキ');
        fireEvent.change(select('底面の区分'), { target: { value: '' } });
        expect(mocks.updateMember).toHaveBeenLastCalledWith('m1', { bottom_class: null });
    });

    it('読み込みの途中でも、指定のある部材を「指定なし」に見せない', async () => {
        let resolve: (value: unknown) => void = () => undefined;
        mocks.get.mockReturnValue(new Promise(done => { resolve = done; }));
        render(<ClassificationSection member={member({ bottom_class: 'FERRO_DECK' })} />);
        expect(select('底面の区分').value).toBe('FERRO_DECK');
        expect(select('底面の区分').selectedOptions[0].textContent).toBe('区分の名前を読み込んでいます…');
        expect(select('側面の区分').value).toBe('');

        resolve({ classes: CLASSES });
        await loaded();
        expect(select('底面の区分').selectedOptions[0].textContent).toBe('フェローデッキ');
    });

    it('一覧に無い区分を指している部材は、その値のまま見せる（別の区分に読み替えない）', async () => {
        render(<ClassificationSection member={member({ side_class: 'FLAT_DECK' })} />);
        await waitFor(() => expect(select('側面の区分').options).toHaveLength(5));
        expect(select('側面の区分').value).toBe('FLAT_DECK');
        expect(select('側面の区分').selectedOptions[0].textContent).toBe('一覧に無い区分（FLAT_DECK）');
        expect(optionTexts('底面の区分')).toEqual([NONE, '普通型枠', '打放型枠', 'フェローデッキ']);
    });

    it('ロック中の部材は変えられない', async () => {
        render(<ClassificationSection member={member({ is_locked: true })} />);
        await loaded();
        expect(select('側面の区分')).toBeDisabled();
        expect(select('底面の区分')).toBeDisabled();
    });

    it('一覧は案件ごとに 1 回だけ読み、別の部材を選んでも読み直さない', async () => {
        const { rerender } = render(<ClassificationSection member={member()} />);
        await loaded();
        rerender(<ClassificationSection member={member({ id: 'm2', name: 'G1', type: 'GIR' })} />);
        render(<ClassificationSection member={member({ id: 'm3', name: 'C1', type: 'COL' })} />);
        expect(screen.getAllByLabelText('側面の区分')).toHaveLength(2);
        for (const element of screen.getAllByLabelText('側面の区分')) {
            expect((element as HTMLSelectElement).options).toHaveLength(4);
        }
        expect(mocks.get).toHaveBeenCalledTimes(1);
    });

    it('一覧を読み込めなかった時はそう伝え、読み込み直せる', async () => {
        mocks.get.mockRejectedValueOnce(new Error('offline'));
        render(<ClassificationSection member={member({ bottom_class: 'FERRO_DECK' })} />);
        expect(await screen.findByRole('alert')).toHaveTextContent('型枠の区分の一覧を読み込めませんでした');
        // 読めていない間も、今の指定は消さずに見せる
        expect(select('底面の区分').value).toBe('FERRO_DECK');
        expect(select('底面の区分').selectedOptions[0].textContent).toBe('区分の名前を読み込めませんでした');

        fireEvent.click(screen.getByRole('button', { name: '読み込み直す' }));
        await loaded();
        expect(screen.queryByRole('alert')).toBeNull();
        expect(select('底面の区分').selectedOptions[0].textContent).toBe('フェローデッキ');
        expect(mocks.get).toHaveBeenCalledTimes(2);
    });
});
