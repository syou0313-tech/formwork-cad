/**
 * 内訳書プレビューの折りたたみ（2026-08-03 段階3-1）
 *
 * 固定する仕様:
 *   - コア型枠の行が 階 → 部位 の2段でまとまり、それぞれ折りたためる
 *   - **折りたたんでも小計・合計の数量は変わらない**（見た目だけの操作）
 *   - 旧キー（部位を問わない単価）に落ちた行は、そうと分かる印が出る
 *
 * バックエンドの rows API はモックする（画面側の組み立てだけを対象にする）。
 */
import React from 'react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';

// vi.mock はファイル先頭へ巻き上げられるため、factory の戻り値に
// トップレベル変数を直接置かない（TDZ で落ちる）。モックは vi.mocked(toast.x) で触る
vi.mock('sonner', () => ({
    toast: { info: vi.fn(), success: vi.fn(), error: vi.fn() },
}));

const rowsMock = vi.fn();
const setOverrideMock = vi.fn();
const clearOverrideMock = vi.fn();
vi.mock('@/services/api', () => ({
    breakdownApi: { rows: (...args: unknown[]) => rowsMock(...args) },
    auxiliaryItemsApi: {
        setOverride: (...args: unknown[]) => setOverrideMock(...args),
        clearOverride: (...args: unknown[]) => clearOverrideMock(...args),
    },
}));

vi.mock('@/store/useProjectStore', () => ({
    useProjectStore: () => ({
        currentProject: { id: 'p1', floors: [{ id: 'f1', members: [] }] },
        currentFloorId: 'f1',
        selectedMemberIds: [],
        setSelection: vi.fn(),
    }),
}));

import { toast } from 'sonner';

import { BreakdownPanel } from '@/components/spreadsheet/BreakdownPanel';

const coreRow = (over: Record<string, unknown>) => ({
    name: '', spec: '普通型枠 地上部', quantity: 0, unit: 'm²',
    unit_price: null, unit_price_missing: true, unit_price_note: '単価未設定',
    count: 1, member_ids: ['m1'], traceable: true,
    floor_id: 'f1', floor_name: '1F', elevation: 0,
    part_group: 'COLUMN', part_group_label: '柱',
    unit_price_key: null, unit_price_key_expected: null, unit_price_is_fallback: false,
    ...over,
});

const RESPONSE = {
    sections: [{
        key: 'core',
        title: '型枠工事',
        rows: [
            coreRow({ name: '柱', part_group: 'COLUMN', part_group_label: '柱', quantity: 150 }),
            coreRow({ name: '梁', part_group: 'BEAM', part_group_label: '梁', quantity: 200,
                      unit_price: 6800, unit_price_missing: false, unit_price_note: null,
                      unit_price_key: 'CORE:NORMAL:ABOVE_GROUND',
                      unit_price_key_expected: 'CORE:NORMAL:ABOVE_GROUND:BEAM',
                      unit_price_is_fallback: true }),
            coreRow({ name: '柱', part_group: 'COLUMN', part_group_label: '柱', quantity: 90,
                      floor_id: 'f2', floor_name: '2F', elevation: 3.5 }),
        ],
        subtotal: 440, subtotal_unit: 'm²', unit_price_missing_count: 2,
    }],
    total_formwork: 440,
    unit_price_missing_count: 2,
};

describe('BreakdownPanel の階・部位の折りたたみ', () => {
    beforeEach(() => {
        rowsMock.mockReset();
        rowsMock.mockResolvedValue(RESPONSE);
    });

    it('階と部位の見出しが出て、階小計は行の積み上げになる', async () => {
        render(<BreakdownPanel onInspectMembers={vi.fn()} />);

        await waitFor(() => expect(screen.getByText(/▾ 1F/)).toBeTruthy());
        // 1F の階小計 = 柱150 + 梁200 = 350.00（1F には 350.00 の行が階小計だけ）
        expect(screen.getAllByText('350.00').length).toBe(1);
        // 2F は 柱90 の1行だけなので「階小計 / 部位小計 / 明細」の3か所に同じ数字が出る
        expect(screen.getAllByText('90.00').length).toBe(3);
        // 部位の見出し
        expect(screen.getByText(/▾ 梁/)).toBeTruthy();
    });

    it('階を折りたたむと明細は隠れるが、合計の数量は変わらない', async () => {
        render(<BreakdownPanel onInspectMembers={vi.fn()} />);
        await waitFor(() => expect(screen.getByText(/▾ 1F/)).toBeTruthy());

        // 折りたたむ前後で総量の表示が動かないこと（畳んでも数量は減らない）。
        // 440.00 は画面上部の「型枠合計」とセクション小計の2か所に出る
        const before = screen.getAllByText('440.00').length;
        fireEvent.click(screen.getByText(/▾ 1F/));

        await waitFor(() => expect(screen.getByText(/▸ 1F/)).toBeTruthy());
        expect(screen.queryByText(/▾ 梁/)).toBeNull();          // 1F の部位が隠れた
        expect(screen.getAllByText('350.00').length).toBe(1);   // 階小計は出たまま
        expect(screen.getAllByText('440.00').length).toBe(before);
    });

    it('「全て折りたたむ」で階・部位がまとめて畳まれ、「全て展開」で戻る', async () => {
        render(<BreakdownPanel onInspectMembers={vi.fn()} />);
        await waitFor(() => expect(screen.getByText(/▾ 1F/)).toBeTruthy());

        fireEvent.click(screen.getByText('▸ 全て折りたたむ'));
        await waitFor(() => expect(screen.queryByText(/▾ 1F/)).toBeNull());
        expect(screen.getByText(/▸ 2F/)).toBeTruthy();

        fireEvent.click(screen.getByText('▾ 全て展開'));
        await waitFor(() => expect(screen.getByText(/▾ 1F/)).toBeTruthy());
        expect(screen.getByText(/▾ 梁/)).toBeTruthy();
    });

    it('旧キーの単価に落ちた行は「部位共通」と表示される（黙って一般単価を使わない）', async () => {
        render(<BreakdownPanel onInspectMembers={vi.fn()} />);
        await waitFor(() => expect(screen.getByText(/▾ 梁/)).toBeTruthy());

        expect(screen.getByText('部位共通')).toBeTruthy();
        expect(screen.getAllByText('単価未設定').length).toBeGreaterThan(0);
    });

    it('部位の分け方が仮であることを画面に出す（顧客未確認の既定値を確定に見せない）', async () => {
        render(<BreakdownPanel onInspectMembers={vi.fn()} />);
        const header = await screen.findByText('型枠工事');
        expect(within(header).getByText(/部位の分け方は仮/)).toBeTruthy();
    });
});

/**
 * 補助項目の上書き（2026-08-03 段階3-3）
 *
 * 固定する仕様:
 *   - 自動算出のままの行には「仮」の印が出る（確定値に見せない）
 *   - ✎ から数量を上書きでき、**理由が空なら保存しない**
 *   - 上書き後は自動算出値が消えずに併記される
 *   - 上書きの解除で自動算出値へ戻せる
 */
const auxRow = (over: Record<string, unknown>) => ({
    name: '打継目地棒', spec: '壁延長に連動', quantity: 188, unit: 'm',
    unit_price: null, unit_price_missing: true, unit_price_note: '単価未設定',
    count: null, member_ids: [], traceable: false,
    floor_id: null, floor_name: null, elevation: null,
    part_group: null, part_group_label: null,
    unit_price_key: null, unit_price_key_expected: null, unit_price_is_fallback: false,
    editable: true, edit_kind: 'auxiliary', edit_key: '打継目地棒',
    auto_quantity: 188, auto_basis: '壁延長に連動',
    is_overridden: false, override_reason: null,
    overridden_by_name: null, overridden_at: null,
    provisional: true, provisional_note: '壁の水平延長をそのまま計上。打継の実配置は未確認',
    remark: '仮）壁の水平延長をそのまま計上。打継の実配置は未確認',
    ...over,
});

const AUX_RESPONSE = {
    sections: [{
        key: 'auxiliary', title: '補助項目',
        rows: [auxRow({})],
        subtotal: null, subtotal_unit: null, unit_price_missing_count: 1,
    }],
    total_formwork: 3460.96,
    unit_price_missing_count: 1,
};

describe('補助項目の上書き', () => {
    beforeEach(() => {
        rowsMock.mockReset();
        setOverrideMock.mockReset();
        clearOverrideMock.mockReset();
        vi.mocked(toast.error).mockReset();
        vi.mocked(toast.success).mockReset();
        rowsMock.mockResolvedValue(AUX_RESPONSE);
    });

    it('自動算出のままの行は「仮」と出る（確定値に見せない）', async () => {
        render(<BreakdownPanel onInspectMembers={vi.fn()} />);
        await waitFor(() => expect(screen.getByText('打継目地棒')).toBeTruthy());
        expect(screen.getByText('仮')).toBeTruthy();
        expect(screen.getByText(/打継の実配置は未確認/)).toBeTruthy();
    });

    it('理由が空なら保存せず、APIを呼ばない（根拠のない上書きを作らない）', async () => {
        render(<BreakdownPanel onInspectMembers={vi.fn()} />);
        await waitFor(() => expect(screen.getByText('打継目地棒')).toBeTruthy());

        fireEvent.click(screen.getByLabelText('打継目地棒 の数量を上書き'));
        fireEvent.change(screen.getByLabelText('上書きする数量'), {
            target: { value: '120' },
        });
        fireEvent.click(screen.getByText('保存'));

        await waitFor(() => expect(toast.error).toHaveBeenCalled());
        expect(setOverrideMock).not.toHaveBeenCalled();
    });

    it('数量と理由を入れると上書きAPIへ渡り、入力欄が閉じる', async () => {
        setOverrideMock.mockResolvedValue({});
        render(<BreakdownPanel onInspectMembers={vi.fn()} />);
        await waitFor(() => expect(screen.getByText('打継目地棒')).toBeTruthy());

        fireEvent.click(screen.getByLabelText('打継目地棒 の数量を上書き'));
        fireEvent.change(screen.getByLabelText('上書きする数量'), {
            target: { value: '120' },
        });
        fireEvent.change(screen.getByLabelText('上書きの理由'), {
            target: { value: '打継の実配置から拾い直し' },
        });
        fireEvent.click(screen.getByText('保存'));

        await waitFor(() => expect(setOverrideMock).toHaveBeenCalledWith(
            'p1', '打継目地棒', 120, '打継の実配置から拾い直し'));
        // 実効値はサーバが決める＝保存後は入力欄を閉じて行を読み直す
        // （画面側で数量を計算し直さない）
        await waitFor(() => expect(screen.queryByLabelText('上書きする数量')).toBeNull());
        expect(toast.success).toHaveBeenCalled();
    });

    it('上書き済みの行は理由と自動算出値を併記し、解除できる', async () => {
        rowsMock.mockResolvedValue({
            ...AUX_RESPONSE,
            sections: [{
                ...AUX_RESPONSE.sections[0],
                rows: [auxRow({
                    quantity: 120, is_overridden: true,
                    override_reason: '打継の実配置から拾い直し',
                    overridden_by_name: '檀社長', provisional: false,
                    provisional_note: null,
                })],
            }],
        });
        clearOverrideMock.mockResolvedValue({});
        render(<BreakdownPanel onInspectMembers={vi.fn()} />);
        await waitFor(() => expect(screen.getByText('人が上書き')).toBeTruthy());

        expect(screen.getByText('120.00')).toBeTruthy();
        expect(screen.getByText('打継の実配置から拾い直し')).toBeTruthy();
        // 自動算出値が消えていない（元がいくらだったか分かる）
        expect(screen.getByText(/自動算出は 188 m/)).toBeTruthy();
        expect(screen.queryByText('仮')).toBeNull();

        fireEvent.click(screen.getByLabelText('打継目地棒 の数量を上書き'));
        fireEvent.click(screen.getByText('上書きを解除'));
        await waitFor(() => expect(clearOverrideMock).toHaveBeenCalledWith(
            'p1', '打継目地棒'));
    });
});


/**
 * 支保工の階高区分（2026-08-03 段階3-2）
 *
 * 固定する仕様:
 *   - 階高が入っていない行は「階高未設定」と分かる（黙って一般単価で通さない）
 *   - 階高が入っている行にはその区分が出て、警告は出ない
 *   - 件数の帯は **単価未設定と別建て**（直し方が違うので混ぜない）
 *   - いまの刻みが「仮」であることが画面に出る
 */
const heightRow = (over: Record<string, unknown>) => ({
    ...coreRow({}),
    support_height_band: null, support_height_band_label: '',
    support_height_m: null, support_height_missing: false,
    ...over,
});

const HEIGHT_RESPONSE = {
    sections: [{
        key: 'core', title: '型枠工事',
        rows: [
            heightRow({ name: '柱', part_group: 'COLUMN', part_group_label: '柱', quantity: 150,
                        floor_id: 'f1', floor_name: '1F',
                        support_height_missing: true }),
            heightRow({ name: '柱', part_group: 'COLUMN', part_group_label: '柱', quantity: 90,
                        floor_id: 'f2', floor_name: '2F', elevation: 4.2,
                        spec: '普通型枠 地上部 階高3.5〜4.5m',
                        support_height_band: 'H4500',
                        support_height_band_label: '階高3.5〜4.5m',
                        support_height_m: 4.2 }),
        ],
        subtotal: 240, subtotal_unit: 'm²', unit_price_missing_count: 2,
        support_height_missing_count: 1,
    }],
    total_formwork: 240,
    unit_price_missing_count: 2,
    support_height_missing_count: 1,
    support_height_bands_note: '支保工の階高区分（仮）: 階高〜3.5m / 階高3.5〜4.5m / 階高4.5m〜',
};

describe('BreakdownPanel の支保工の階高区分', () => {
    beforeEach(() => {
        rowsMock.mockReset();
        rowsMock.mockResolvedValue(HEIGHT_RESPONSE);
    });

    it('階高が未入力の行に「階高未設定」が出る（区分を推測しない）', async () => {
        render(<BreakdownPanel onInspectMembers={vi.fn()} />);
        await waitFor(() => expect(screen.getAllByText('階高未設定').length).toBeGreaterThan(0));

        // 未設定は 1 行だけ（階高を入れた 2F の行には出ない）
        expect(screen.getAllByText('階高未設定')).toHaveLength(1);
    });

    it('区分が決まった行は品質・寸法に区分が出る', async () => {
        render(<BreakdownPanel onInspectMembers={vi.fn()} />);
        await waitFor(() => expect(
            screen.getByText('普通型枠 地上部 階高3.5〜4.5m')).toBeTruthy());
    });

    it('件数の帯は単価未設定と別建てで出る（直し方が違うので混ぜない）', async () => {
        render(<BreakdownPanel onInspectMembers={vi.fn()} />);
        await waitFor(() => expect(
            screen.getByText(/階高区分の単価が未適用/)).toBeTruthy());

        // 単価未設定の帯も並んで出ている（片方が片方を隠さない）
        expect(screen.getByText(/金額未計上/)).toBeTruthy();
    });

    it('いまの刻みが「仮」であることが画面に出る', async () => {
        render(<BreakdownPanel onInspectMembers={vi.fn()} />);
        await waitFor(() => expect(
            screen.getByText(/支保工の階高区分（仮）/)).toBeTruthy());
    });

    it('階高が全て入っていれば警告は出ない', async () => {
        rowsMock.mockResolvedValue({
            ...HEIGHT_RESPONSE,
            sections: [{
                ...HEIGHT_RESPONSE.sections[0],
                rows: [HEIGHT_RESPONSE.sections[0].rows[1]],
                support_height_missing_count: 0,
            }],
            support_height_missing_count: 0,
        });
        render(<BreakdownPanel onInspectMembers={vi.fn()} />);
        await waitFor(() => expect(
            screen.getByText('普通型枠 地上部 階高3.5〜4.5m')).toBeTruthy());

        expect(screen.queryByText('階高未設定')).toBeNull();
        expect(screen.queryByText(/階高区分の単価が未適用/)).toBeNull();
    });
});

/**
 * 労務費と法定福利費（2026-08-03 段階3-5）
 *
 * 固定する仕様:
 *   - 労務比率が入っていない行は、金額 0 円でなく「労務比率未設定」と出る
 *   - 1行でも欠けていれば「法定福利費が未計上」の帯が出る（画面と Excel を食い違わせない）
 *   - 全行に入っていれば労務費が金額で出て、帯は消える
 */
const laborResponse = (over: Record<string, unknown>) => ({
    sections: [{
        key: 'core',
        title: '型枠工事',
        rows: [
            coreRow({
                name: '柱', quantity: 100, unit_price: 6800,
                unit_price_missing: false, unit_price_note: null,
                labor_ratio: 0.55, labor_cost: 374000, labor_ratio_missing: false,
            }),
            coreRow({
                name: '梁', part_group: 'BEAM', part_group_label: '梁',
                quantity: 200, unit_price: 5900,
                unit_price_missing: false, unit_price_note: null,
                ...(over.secondRow as Record<string, unknown> ?? {}),
            }),
        ],
        subtotal: 300, subtotal_unit: 'm²', unit_price_missing_count: 0,
    }],
    total_formwork: 300,
    unit_price_missing_count: 0,
    ...over,
});

describe('BreakdownPanel の労務費・法定福利費', () => {
    beforeEach(() => {
        rowsMock.mockReset();
    });

    it('労務比率が未設定の行は金額でなく「労務比率未設定」を出す', async () => {
        rowsMock.mockResolvedValue(laborResponse({
            secondRow: { labor_ratio: null, labor_cost: null, labor_ratio_missing: true },
            labor_ratio_missing_count: 1,
            legal_welfare_blocked: true,
            legal_welfare_note: '労務比率未設定のため法定福利費を計上していません',
            labor_total: null,
        }));
        render(<BreakdownPanel onInspectMembers={vi.fn()} />);

        await waitFor(() => expect(screen.getAllByText('労務比率未設定').length).toBeGreaterThan(0));
        // 0 円と書いていないこと（0 は「労務費が 0 円の行」に見えてしまう）
        expect(screen.queryByText('0')).toBeNull();
        // 法定福利費が計上できないことを帯で明示する
        expect(screen.getByText(/法定福利費が未計上/)).toBeInTheDocument();
    });

    it('全行に労務比率が入っていれば労務費が出て警告が消える', async () => {
        rowsMock.mockResolvedValue(laborResponse({
            secondRow: { labor_ratio: 0.55, labor_cost: 649000, labor_ratio_missing: false },
            labor_ratio_missing_count: 0,
            legal_welfare_blocked: false,
            legal_welfare_note: '率が未入力の間は金額を出しません',
            labor_total: 1023000,
        }));
        render(<BreakdownPanel onInspectMembers={vi.fn()} />);

        await waitFor(() => expect(screen.getByText('374,000')).toBeInTheDocument());
        expect(screen.getByText('649,000')).toBeInTheDocument();
        // 労務費合計（法定福利費の課税標準）を見出しに出す
        expect(screen.getByText('1,023,000')).toBeInTheDocument();
        expect(screen.queryByText(/法定福利費が未計上/)).toBeNull();
        expect(screen.queryByText('労務比率未設定')).toBeNull();
    });

    it('「どの行に労務比率を入れれば直るか」を画面に名指しで出す', async () => {
        // 労務比率は単価と違いフォールバックしない。件数だけ出しても、
        // 約400行のカタログから当たりキーを突き止める手段が利用者に無い
        // （管理画面の旧案内どおり「部位共通」に入れても直らない）
        rowsMock.mockResolvedValue(laborResponse({
            secondRow: {
                labor_ratio: null, labor_cost: null, labor_ratio_missing: true,
                labor_ratio_key: 'CORE:NORMAL:ABOVE_GROUND:BEAM',
            },
            labor_ratio_missing_count: 1,
            legal_welfare_blocked: true,
            legal_welfare_note: '労務比率未設定のため法定福利費を計上していません',
            labor_ratio_missing_keys: ['CORE:NORMAL:ABOVE_GROUND:BEAM'],
            labor_ratio_hint:
                '単価マスタの次の行に労務比率を入力してください: CORE:NORMAL:ABOVE_GROUND:BEAM',
            labor_total: null,
        }));
        render(<BreakdownPanel onInspectMembers={vi.fn()} />);

        await waitFor(() => expect(
            screen.getByText(/CORE:NORMAL:ABOVE_GROUND:BEAM/)).toBeInTheDocument());
        expect(screen.getByText(/単価マスタの次の行に労務比率を入力してください/))
            .toBeInTheDocument();
    });
});

/**
 * 歩掛による労務費（2026-08-12 G-3 訂正3）
 *
 * 固定する仕様:
 *   - 歩掛で出した行は金額の下に「延べ人工（歩掛 …）」を出す
 *     ＝制度が求める「労務費と歩掛を併せて示す」を画面でも満たす
 *   - 労務単価が未設定の行は金額を出さず「労務単価未設定」と言う（0 円で通さない）
 *   - その警告は「労務比率未設定」と**別の帯**に出る（直す場所が違うため）
 */
const productivityRow = (over: Record<string, unknown> = {}) => coreRow({
    name: '柱', part_group: 'COLUMN', part_group_label: '柱', quantity: 100,
    unit_price: 6800, unit_price_missing: false, unit_price_note: null,
    labor_ratio: null, labor_ratio_missing: false, labor_ratio_key: 'CORE:NORMAL:ABOVE_GROUND',
    productivity: 0.25, man_days: 25, labor_basis: 'productivity',
    labor_cost: 600000, labor_unit_price_missing: false, labor_ratio_ignored: false,
    labor_computable: true,
    ...over,
});

const productivityResponse = (row: Record<string, unknown>, top: Record<string, unknown> = {}) => ({
    sections: [{
        key: 'core', title: '型枠工事', rows: [row],
        subtotal: 100, subtotal_unit: 'm²', unit_price_missing_count: 0,
        labor_ratio_missing_count: 0, labor_unit_price_missing_count: 0,
    }],
    total_formwork: 100,
    unit_price_missing_count: 0,
    labor_ratio_missing_count: 0,
    labor_unit_price_missing_count: 0,
    labor_unit_price_hint: '',
    man_days_total: 25,
    legal_welfare_blocked: false,
    ...top,
});

describe('BreakdownPanel の歩掛表示', () => {
    beforeEach(() => {
        rowsMock.mockReset();
    });

    it('歩掛で出した行は延べ人工と歩掛を金額に添える', async () => {
        rowsMock.mockResolvedValue(productivityResponse(productivityRow()));
        render(<BreakdownPanel onInspectMembers={vi.fn()} />);

        expect(await screen.findByText('600,000')).toBeInTheDocument();
        expect(screen.getByText(/25 人日（歩掛 0\.25）/)).toBeInTheDocument();
        // 合計側にも延べ人工が出る（元請へ「何人工か」を示せる状態）
        expect(screen.getByText(/延べ人工/)).toBeInTheDocument();
    });

    it('労務単価が未設定なら金額でなく「労務単価未設定」を出す', async () => {
        rowsMock.mockResolvedValue(productivityResponse(
            productivityRow({ labor_cost: null, labor_unit_price_missing: true }),
            {
                labor_unit_price_missing_count: 1,
                labor_unit_price_hint: '労務単価未設定のため歩掛のある行の労務費を計上していません',
                legal_welfare_blocked: true,
            },
        ));
        render(<BreakdownPanel onInspectMembers={vi.fn()} />);

        // 行のセル（0 円と書かない）
        expect(await screen.findByText('労務単価未設定')).toBeInTheDocument();
        // 上部の帯（直す場所を名指しする）。労務比率の帯は出さない
        expect(screen.getByText(/⚠ 労務単価未設定/)).toBeInTheDocument();
        expect(screen.queryByText(/⚠ 労務比率未設定/)).not.toBeInTheDocument();
    });
});
