import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    role: 'member',
    handleCalculate: vi.fn(),
    isCalculating: false,
    resume: vi.fn(),
}));

vi.mock('next/link', () => ({
    default: ({ children, ...props }: React.AnchorHTMLAttributes<HTMLAnchorElement>) => (
        <a {...props}>{children}</a>
    ),
}));
vi.mock('sonner', () => ({
    toast: {
        dismiss: vi.fn(),
        error: vi.fn(),
        loading: vi.fn(),
        success: vi.fn(),
        warning: vi.fn(),
    },
}));

vi.mock('@/components/Canvas2D', () => ({ Canvas2D: () => null }));
vi.mock('@/components/Canvas3D', () => ({ Canvas3D: () => null }));
vi.mock('@/components/PropertyPanel', () => ({ PropertyPanel: () => <aside data-testid="property-panel" /> }));
vi.mock('@/components/SpreadsheetPanel', () => ({
    SpreadsheetPanel: ({ sidePanel }: { sidePanel?: React.ReactNode }) => <div data-testid="sheet">{sidePanel}</div>,
}));
vi.mock('@/components/MLITExportPanel', () => ({
    MLITExportPanel: ({ onClose }: { onClose: () => void }) => <button onClick={onClose}>帳票の出力を閉じる</button>,
}));
vi.mock('@/components/ErrorModal', () => ({ ErrorModal: () => null }));
vi.mock('@/components/HistoryControl', () => ({ HistoryControl: () => null }));
vi.mock('@/components/ImportProgressCard', () => ({ ImportProgressCard: () => null }));
vi.mock('@/components/Sidebar', () => ({ default: () => null }));
vi.mock('@/components/CalculationModal', () => ({ CalculationModal: () => null }));
vi.mock('@/features/readiness/ReadinessChips', () => ({ ReadinessChips: () => null }));
vi.mock('@/hooks/useUndoRedo', () => ({ useUndoRedo: vi.fn(), useUnsavedGuard: vi.fn() }));
vi.mock('@/components/MemberConflictDialog', () => ({ MemberConflictDialog: () => null }));
vi.mock('@/components/SaveStatusIndicator', () => ({ SaveStatusIndicator: () => null }));
vi.mock('@/hooks/useProjectLoading', () => ({ useProjectLoading: vi.fn() }));
vi.mock('@/services/importTaskWatcher', () => ({
    importTaskWatcher: { resume: mocks.resume },
}));
vi.mock('@/services/api', () => ({
    membersApi: { list: vi.fn() },
    projectsApi: {},
    spatialCalcApi: { applyNudge: vi.fn(), validate: vi.fn() },
}));
vi.mock('@/store/useAuthStore', () => ({
    useAuthStore: () => ({ logout: vi.fn(), user: { full_name: 'Test User', role: mocks.role }, isLoading: false }),
}));

const projectState = {
    activeImportTask: null,
    nextStep: { projectId: 'project-1', action: { target: 'review', label_ja: '図面と見比べて直す（2件）' } },
    isTableFocused: false,
    currentProject: {
        id: 'project-1',
        name: '案件1',
        quantity_basis: 'design',
    },
    currentFloorId: null,
    viewMode: '2d',
    isMeasurementMode: false,
    drawMode: null,
    setDrawMode: vi.fn(),
    toggleViewMode: vi.fn(),
    setMeasurementMode: vi.fn(),
    setFloorMembers: vi.fn(),
    calculationSettingsOpen: false,
    setCalculationSettingsOpen: vi.fn(),
    setWatchOpen: vi.fn(),
    setQuestionListOpen: vi.fn(),
};

vi.mock('@/store/useProjectStore', () => ({
    useProjectStore: (selector?: (state: typeof projectState) => unknown) => (
        selector ? selector(projectState) : projectState
    ),
}));
vi.mock('@/hooks/useCalculation', () => ({
    useCalculation: () => ({
        isCalculating: mocks.isCalculating,
        calculationResult: null,
        calculationProgress: null,
        calculationMode: 'standard',
        handleCalculate: mocks.handleCalculate,
        handleModeChange: vi.fn(),
    }),
}));

import { toast } from 'sonner';
import { spatialCalcApi } from '@/services/api';
import ProjectPage from './page';

describe('ProjectPage 積算buttonの多重起動防止', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        mocks.isCalculating = false;
    });

    afterEach(() => { mocks.role = 'member'; });

    it('閲覧者も質問と帳票は開ける。積算の実行は理由を添えて無効にする', async () => {
        mocks.role = 'viewer';
        const params = Promise.resolve({ id: 'project-1' });
        await act(async () => { render(<ProjectPage params={params} />); });
        expect(screen.getByRole('button', { name: '質問の一覧' })).toBeEnabled();
        expect(screen.getByRole('button', { name: '帳票を出力' })).toBeEnabled();
        const calculate = screen.getByRole('button', { name: '積算を実行' });
        expect(calculate).toBeDisabled();
        expect(calculate.title).toContain('閲覧者');
        fireEvent.click(calculate);
        expect(mocks.handleCalculate).not.toHaveBeenCalled();
    });

    it('積算中はdisabledと文言で示し、clickしても再起動しない', async () => {
        mocks.isCalculating = true;
        const params = Promise.resolve({ id: 'project-1' });
        await act(async () => { render(<ProjectPage params={params} />); });

        const button = screen.getByRole('button', { name: '積算中' });
        expect(button).toBeDisabled();
        expect(button).toHaveAttribute('aria-disabled', 'true');
        expect(screen.getByRole('button', { name: '帳票を出力' })).toBeDisabled();
        fireEvent.click(button);
        expect(mocks.handleCalculate).not.toHaveBeenCalled();
        expect(mocks.resume).toHaveBeenCalledWith('project-1');
    });
});

describe('積算の設定の入口（2026-11-11）', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        mocks.isCalculating = false;
    });

    it('「その他」を探さず質問の一覧を開ける。積算を実行しない', async () => {
        const params = Promise.resolve({ id: 'project-1' });
        await act(async () => { render(<ProjectPage params={params} />); });
        const button = screen.getByRole('button', { name: '質問の一覧' });
        expect(button.closest('details')).toBeNull();
        fireEvent.click(button);
        expect(projectState.setQuestionListOpen).toHaveBeenCalledWith(true);
        expect(mocks.handleCalculate).not.toHaveBeenCalled();
    });

    it('同じ案件の準備判定を表示し、積算や承認をせずヘッダーから帳票を選べる', async () => {
        const params = Promise.resolve({ id: 'project-1' });
        await act(async () => { render(<ProjectPage params={params} />); });
        const guidance = screen.getByTitle('図面と見比べて直す（2件）');
        expect(guidance).toHaveTextContent(/次にすること.*図面と見比べて直す/);
        expect(guidance.querySelector('span')).toHaveClass('sr-only', '2xl:not-sr-only');
        const button = screen.getByRole('button', { name: '帳票を出力' });
        expect(button.closest('details')).toBeNull();
        expect(button.title).toContain('数量表Excel・計算根拠書PDF');
        fireEvent.click(button);
        fireEvent.click(screen.getByText('帳票の出力を閉じる'));
        expect(screen.queryByText('帳票の出力を閉じる')).toBeNull();
        expect(mocks.handleCalculate).not.toHaveBeenCalled();
    });

    it('別の案件へ移動してデータ待ちの間、前の案件の次の作業・出力・積算を使わせない', async () => {
        const params = Promise.resolve({ id: 'project-2' });
        await act(async () => { render(<ProjectPage params={params} />); });
        expect(screen.queryByText(/図面と見比べて直す/)).toBeNull();
        expect(screen.getByRole('button', { name: '帳票を出力' })).toBeDisabled();
        expect(screen.getByRole('button', { name: '積算を実行' })).toBeDisabled();
    });

    it('「その他」から開き、メニューは閉じる', async () => {
        const params = Promise.resolve({ id: 'project-1' });
        await act(async () => { render(<ProjectPage params={params} />); });

        const menu = screen.getByLabelText('その他の操作').closest('details')!;
        menu.open = true;
        fireEvent.click(screen.getByRole('button', { name: '⚙ 積算の設定を変える' }));
        expect(projectState.setCalculationSettingsOpen).toHaveBeenCalledWith(true);
        expect(menu.open).toBe(false);
    });
});

describe('プロパティ欄の置き場所', () => {
    const renderPage = async () => {
        const params = Promise.resolve({ id: 'project-1' });
        await act(async () => { render(<ProjectPage params={params} />); });
    };

    afterEach(() => {
        projectState.isTableFocused = false;
    });

    it('通常は表の外（画面の右）に置く', async () => {
        await renderPage();
        expect(screen.getByTestId('sheet')).not.toContainElement(screen.getByTestId('property-panel'));
    });

    it('表を広げている間は表の中（帯の下）に置き、1 つだけ描く', async () => {
        projectState.isTableFocused = true;
        await renderPage();
        expect(screen.getAllByTestId('property-panel')).toHaveLength(1);
        expect(screen.getByTestId('sheet')).toContainElement(screen.getByTestId('property-panel'));
    });
});

describe('整合性検証のボタン（2026-11-28・決定 15 の ④）', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        mocks.isCalculating = false;
    });

    it('見張りの疑いを警告に出し、見張りの画面を開ける（旧版は常に「正常」と出した）', async () => {
        vi.mocked(spatialCalcApi.validate).mockResolvedValue({
            items: [{ key: 'connectivity_floating', kind: 'connectivity', title: '両端が柱・壁・梁に乗っていない梁 1 本',
                evidence: '', state: 'unanswered', resolved: false, handling: 'ask', question: '' }],
            open: 1, total: 1, checks: [], not_checked: [], cleared_old_marks: 0,
        });
        const params = Promise.resolve({ id: 'project-1' });
        await act(async () => { render(<ProjectPage params={params} />); });
        await act(async () => {
            fireEvent.click(screen.getByRole('button', { name: '🛡️ 支えの過不足をしらべる（整合性の検証）' }));
        });
        expect(spatialCalcApi.validate).toHaveBeenCalledWith('project-1');
        expect(toast.success).not.toHaveBeenCalled();
        const [message, options] = vi.mocked(toast.warning).mock.calls[0] as unknown as [string, { action: { onClick: () => void } }];
        expect(message).toContain('両端が柱・壁・梁に乗っていない梁 1 本');
        options.action.onClick();
        expect(projectState.setWatchOpen).toHaveBeenCalledWith(true);
    });
});
