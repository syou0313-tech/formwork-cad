import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const state = vi.hoisted(() => ({
    currentProject: null as unknown,
    currentFloorId: 'floor-rf',
    selectMember: () => undefined,
    clearSelection: () => undefined,
    setCurrentFloor: () => undefined,
}));

vi.mock('@/store/useProjectStore', () => ({ useProjectStore: () => state }));

import { WarningList } from './WarningList';

const member = (id: string, extra: Record<string, unknown> = {}) => ({
    id, name: 'C1', type: 'COL', needs_review: true, review_reason: '符号表に RF の断面が無い符号です',
    formwork_area: null, integrity_status: null, ...extra,
});

describe('WarningList（要確認の一覧）', () => {
    it('削除の印が付いた部材（外した部材）は、この階の件数にも他の階の件数にも数えない', () => {
        state.currentProject = {
            id: 'project-1',
            floors: [
                { id: 'floor-rf', name: 'RF', members: [
                    member('m1'),
                    // 取込が「下の階で終わる柱」として外した柱。表には取り消し線つきで残るが、直すものではない
                    member('m2', { is_deleted: true }),
                    member('m3', { is_deleted: true, integrity_status: 'INVALID' }),
                ] },
                { id: 'floor-4f', name: '4F', members: [member('m4', { is_deleted: true })] },
                { id: 'floor-3f', name: '3F', members: [member('m5'), member('m6', { is_deleted: true })] },
            ],
        };
        render(<WarningList />);

        expect(screen.getByText('⚠️ 要確認 (1件)')).toBeInTheDocument();
        expect(screen.getByText('3F ⚠1')).toBeInTheDocument();
        expect(screen.queryByText(/4F ⚠/)).toBeNull();
    });

    it('外した部材しか無い階は「重大な警告はありません」になる', () => {
        state.currentProject = {
            id: 'project-1',
            floors: [{ id: 'floor-rf', name: 'RF', members: [member('m2', { is_deleted: true })] }],
        };
        render(<WarningList />);

        expect(screen.getByText('この階に重大な警告はありません')).toBeInTheDocument();
        expect(screen.queryByText(/要確認 \(/)).toBeNull();
    });
});
