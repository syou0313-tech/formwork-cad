/** 役割の表示名と、招待で与えられる役割（最終判定は backend の can_assign_role） */
export const ROLE_LABELS: Record<string, string> = {
    owner: 'オーナー',
    admin: '管理者',
    member: 'メンバー',
    viewer: '閲覧者',
};

const INVITABLE_BY_ROLE: Record<string, string[]> = {
    owner: ['owner', 'admin', 'member', 'viewer'],
    admin: ['admin', 'member', 'viewer'],
};

export function assignableRoles(callerRole: string | null | undefined): string[] {
    return INVITABLE_BY_ROLE[(callerRole ?? '').toLowerCase()] ?? [];
}
