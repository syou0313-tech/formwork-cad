import { MemberMaster, MemberMasterCreate, MemberMasterUpdate } from '@/types/master';

const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8085';

function getErrorMessage(error: any): string {
    if (error.message === 'Failed to fetch') {
        return 'ネットワークエラー: サーバーに接続できません。';
    }
    return error.message || '不明なエラーが発生しました';
}

async function fetchWithRetry(url: string, options: RequestInit = {}, retries = 2): Promise<Response> {
    for (let i = 0; i <= retries; i++) {
        try {
            const response = await fetch(url, options);
            return response;
        } catch (error) {
            if (i === retries) throw error;
            await new Promise(resolve => setTimeout(resolve, Math.pow(2, i) * 1000));
        }
    }
    throw new Error('Max retries reached');
}

/**
 * 部材マスター一覧を取得
 */
export async function fetchMemberMasters(projectId: string): Promise<MemberMaster[]> {
    try {
        const response = await fetchWithRetry(`${API_BASE}/api/master/members?project_id=${projectId}`);
        if (!response.ok) {
            throw new Error('部材マスターの取得に失敗しました');
        }
        return response.json();
    } catch (error) {
        throw new Error(getErrorMessage(error));
    }
}

/**
 * 部材マスターを作成
 */
export async function createMemberMaster(data: MemberMasterCreate): Promise<MemberMaster> {
    const response = await fetch(`${API_BASE}/api/master/members`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data)
    });
    if (!response.ok) throw new Error('部材マスターの作成に失敗しました');
    return response.json();
}

/**
 * 部材マスターを更新
 */
export async function updateMemberMaster(id: string, data: MemberMasterUpdate): Promise<MemberMaster> {
    const response = await fetch(`${API_BASE}/api/master/members/${id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data)
    });
    if (!response.ok) throw new Error('部材マスターの更新に失敗しました');
    return response.json();
}

/**
 * 部材マスターを削除
 */
export async function deleteMemberMaster(id: string): Promise<void> {
    const response = await fetch(`${API_BASE}/api/master/members/${id}`, {
        method: 'DELETE'
    });
    if (!response.ok) throw new Error('部材マスターの削除に失敗しました');
}
