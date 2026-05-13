/**
 * API クライアント
 * バックエンドとの通信を一元管理
 */
import axios from 'axios';

// API_URLをエクスポートしてコンポーネントで使えるようにする
// デフォルトを空文字にすることで、Next.jsのRewriteプロキシ（/api -> localhost:8000）を経由させる
export const API_URL = process.env.NEXT_PUBLIC_API_URL || '';

export const api = axios.create({
    baseURL: API_URL,
    headers: {
        'Content-Type': 'application/json',
    },
    withCredentials: true, // Cookie（セッション）を含める
});

// エラーハンドリング
api.interceptors.response.use(
    (response) => response,
    (error) => {
        const status = error.response?.status;
        // 統一エラー形式（新）と従来形式（旧）の両方をサポート
        const msg = error.response?.data?.error?.message
            || error.response?.data?.detail
            || error.message
            || 'An unexpected error occurred';

        console.error('API Error:', error.response?.data || error.message);

        // 401 Unauthorized の場合はログイン画面へリダイレクト
        if (status === 401 && typeof window !== 'undefined') {
            // 無限リダイレクトを避けるため、現在のパスを確認
            if (!window.location.pathname.includes('/login')) {
                import('sonner').then(({ toast }) => {
                    toast.error('セッションが切れました。再ログインしてください。');
                });
                // 少し遅延させてトーストを見せてから遷移
                setTimeout(() => {
                    window.location.href = `/login?redirect=${encodeURIComponent(window.location.pathname)}`;
                }, 1500);
            }
        } else if (typeof window !== 'undefined') {
            import('sonner').then(({ toast }) => {
                toast.error(`System Error: ${msg}`);
            });
        }
        return Promise.reject(error);
    }
);

// Projects API
export const projectsApi = {
    list: () => api.get('/api/projects'),
    create: (data: { name: string; description?: string }) => api.post('/api/projects', data),
    get: (id: string) => api.get(`/api/projects/${id}`),
    update: (id: string, data: { name?: string; description?: string; settings?: Record<string, unknown> }) =>
        api.put(`/api/projects/${id}`, data),
    delete: (id: string) => api.delete(`/api/projects/${id}`),
    importDxf: async (projectId: string, floorId: string, file: File) => {
        const formData = new FormData();
        formData.append('file', file);
        const res = await api.post(`/api/projects/${projectId}/floors/${floorId}/import/dxf`, formData, {
            headers: { 'Content-Type': 'multipart/form-data' },
        });
        return res.data;
    },
    importAI: async (projectId: string, floorId: string, file: File, useMock: boolean = false) => {
        const formData = new FormData();
        formData.append('file', file);
        const res = await api.post(`/api/projects/${projectId}/floors/${floorId}/import/ai`, formData, {
            params: { use_mock: useMock },
            headers: { 'Content-Type': 'multipart/form-data' },
        });
        return res.data;
    },
    // Phase 9: 承認（ロック）機能
    approve: async (projectId: string, data: { safety_factor?: number; comment?: string } = {}) => {
        const res = await api.post(`/api/projects/${projectId}/approve`, data);
        return res.data;
    },
    revokeApproval: async (projectId: string) => {
        const res = await api.post(`/api/projects/${projectId}/revoke-approval`);
        return res.data;
    },
};

// Members API
export const membersApi = {
    list: (floorId: string) => api.get(`/api/floors/${floorId}/members`),
    create: (floorId: string, data: unknown) => api.post(`/api/floors/${floorId}/members`, data),
    get: (id: string) => api.get(`/api/members/${id}`),
    update: (id: string, data: unknown) => api.put(`/api/members/${id}`, data),
    delete: (id: string) => api.delete(`/api/members/${id}`),
    // Bulk Create Members
    bulkCreateMembers: async (floorId: string, members: unknown[]) => {
        const res = await api.post(`/api/floors/${floorId}/members/bulk`, members);
        return res.data;
    }
};

// Master Data API
export const masterDataApi = {
    get: () => api.get('/api/master-data'),
};

// Calculation API
export const calculationApi = {
    get: (projectId: string, mode: 'standard' | 'net' | 'diff' = 'standard') =>
        api.get(`/api/projects/${projectId}/calculation`, { params: { mode } }),
    recalc: (projectId: string) => api.post(`/api/projects/${projectId}/calculation/recalc`),
    diff: (projectId: string) => api.get(`/api/projects/${projectId}/calculation`, { params: { mode: 'diff' } }),
    // Calculation (Alias to recalc)
    calculate: async (projectId: string) => {
        const res = await api.post(`/api/projects/${projectId}/calculation/recalc`);
        return res.data;
    },
    // Export URL Helper
    getExportUrl: (projectId: string, format: 'csv' | 'excel' | 'pdf') => {
        return `${API_URL}/api/projects/${projectId}/export/${format}`;
    },
    // SSE Stream - リアルタイム進捗配信
    streamCalculation: (
        projectId: string,
        callbacks: {
            onStart?: (data: { total_members: number; message: string }) => void;
            onProgress?: (data: { current: number; total: number; percent: number; member_name: string; member_type: string }) => void;
            onComplete?: (data: { message: string; result: unknown }) => void;
            onError?: (error: string) => void;
        }
    ): EventSource => {
        const eventSource = new EventSource(`/api/projects/${projectId}/calculation/stream`, {
            withCredentials: true
        });

        eventSource.addEventListener('start', (event) => {
            const data = JSON.parse((event as MessageEvent).data);
            callbacks.onStart?.(data);
        });

        eventSource.addEventListener('progress', (event) => {
            const data = JSON.parse((event as MessageEvent).data);
            callbacks.onProgress?.(data);
        });

        eventSource.addEventListener('complete', (event) => {
            const data = JSON.parse((event as MessageEvent).data);
            callbacks.onComplete?.(data);
            eventSource.close();
        });

        eventSource.addEventListener('error', () => {
            callbacks.onError?.('接続エラーが発生しました');
            eventSource.close();
        });

        return eventSource;
    },
};

// Spatial Calculation API (Strict 3D) - Async Task Pattern
export const spatialCalcApi = {
    // Start calculation - returns 202 with task_id
    startCalculation: async (projectId: string) => {
        const res = await api.post(`/api/spatial-calc/calculate/quantities`, null, {
            params: { project_id: projectId } // Use Query Param as per FastAPI definition
        });
        return res.data; // { task_id: '...', message: '...' }
    },
    // Poll task status
    getTaskStatus: async (taskId: string) => {
        const res = await api.get(`/api/spatial-calc/tasks/${taskId}`);
        return res.data;
    },
    // Get Net Geometries (SFCGAL results)
    getNetGeometries: async (floorId: string) => {
        const res = await api.get(`/api/spatial-calc/floors/${floorId}/net-geometries`);
        return res.data;
    },
    // Nudge (Snap to Grid) - Sync
    applyNudge: async (projectId: string) => {
        const res = await api.post(`/api/spatial-calc/nudge`, null, {
            params: { project_id: projectId } // Use Query Param
        });
        return res.data; // { message: string, snapped_count: number }
    },
    // Validate Integrity - Sync
    validate: async (projectId: string) => {
        const res = await api.post(`/api/spatial-calc/validate`, null, {
            params: { project_id: projectId } // Use Query Param
        });
        return res.data; // { validated_count: number, isolated_count: number }
    },
};

// AI Analysis API
export const analysisApi = {
    upload: async (file: File) => {
        const formData = new FormData();
        formData.append('file', file);
        const res = await api.post('/api/analysis/upload', formData, {
            headers: {
                'Content-Type': 'multipart/form-data',
            },
        });
        return res.data;
    },
    confirm: async (floorId: string, members: unknown[]) => {
        const res = await api.post('/api/analysis/confirm', {
            floor_id: floorId,
            members: members
        });
        return res.data;
    },
    // New Neuro-Symbolic Analysis
    triggerNeuroSymbolicAnalysis: async (projectId: string, instructions?: string) => {
        const res = await api.post('/api/analysis/neuro-symbolic/calculate', {
            project_id: projectId,
            instructions: instructions
        });
        return res.data;
    }
};

// Snapshots API
export const snapshotsApi = {
    list: (projectId: string) => api.get(`/api/projects/${projectId}/snapshots`),
    create: (projectId: string, data: { name: string; description?: string; data: unknown }) =>
        api.post(`/api/projects/${projectId}/snapshots`, data),
    restore: (snapshotId: string) => api.post(`/api/snapshots/${snapshotId}/restore`),
};

// Audit API
export const auditApi = {
    getMemberAudit: async (memberId: string) => {
        const res = await api.get(`/api/audit/members/${memberId}`);
        return res.data;
    }
};

// Health API
export const healthApi = {
    check: () => api.get('/api/health'),
};

// Grids API
export const gridsApi = {
    list: async (floorId: string) => {
        const res = await api.get(`/api/floors/${floorId}/grids`);
        return res.data;
    },
    create: async (floorId: string, data: { axis_type: string; label: string; coordinate: number }) => {
        const res = await api.post(`/api/floors/${floorId}/grids`, data);
        return res.data;
    },
    update: async (gridId: string, data: { axis_type: string; label: string; coordinate: number }) => {
        const res = await api.put(`/api/grids/${gridId}`, data);
        return res.data;
    },
    delete: async (gridId: string) => {
        const res = await api.delete(`/api/grids/${gridId}`);
        return res.data;
    },
};

// Openings API
export const openingsApi = {
    list: async (memberId: string) => {
        const res = await api.get(`/api/members/${memberId}/openings`);
        return res.data;
    },
    create: async (memberId: string, data: { type: string; name?: string; width: number; height: number; offset_x?: number; offset_z?: number }) => {
        const res = await api.post(`/api/members/${memberId}/openings`, data);
        return res.data;
    },
    update: async (openingId: string, data: { type: string; name?: string; width: number; height: number; offset_x?: number; offset_z?: number }) => {
        const res = await api.put(`/api/openings/${openingId}`, data);
        return res.data;
    },
    delete: async (openingId: string) => {
        const res = await api.delete(`/api/openings/${openingId}`);
        return res.data;
    },
};
