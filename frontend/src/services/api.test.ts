import axios, { AxiosError } from 'axios';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { api, calculationDetailApi, drawingsApi, faceClassesApi, projectsApi, readingReviewApi, spatialCalcApi } from './api';

const mocks = vi.hoisted(() => ({ toastError: vi.fn() }));
vi.mock('sonner', () => ({ toast: { error: mocks.toastError } }));

const originalAdapter = api.defaults.adapter;

describe('background task polling error notification', () => {
    beforeEach(() => {
        vi.useFakeTimers();
        vi.clearAllMocks();
        vi.spyOn(console, 'error').mockImplementation(() => {});
    });

    afterEach(() => {
        api.defaults.adapter = originalAdapter;
        vi.clearAllTimers();
        vi.useRealTimers();
        vi.restoreAllMocks();
    });

    function rejectRequest(status?: number) {
        api.defaults.adapter = async config => {
            throw new AxiosError('Network Error', 'ERR_NETWORK', config, undefined,
                status === undefined ? undefined : {
                    status, statusText: 'Synthetic failure', config, headers: {}, data: {},
                });
        };
    }

    it('画面を閉じた時の通信中止を障害として表示せず、通常のエラーは残す', async () => {
        const controller = new AbortController();
        controller.abort();
        await expect(api.get('/api/projects/test/takeoff-review', { signal: controller.signal }))
            .rejects.toMatchObject({ code: 'ERR_CANCELED' });
        expect(console.error).not.toHaveBeenCalled();
        rejectRequest(500);
        await expect(api.get('/api/projects/test/takeoff-review')).rejects.toBeDefined();
        expect(console.error).toHaveBeenCalledOnce();
    });

    it('bounds only status polling to 15 seconds without changing other API timeouts', async () => {
        const requests: Array<{ url?: string; timeout?: number }> = [];
        api.defaults.adapter = async config => {
            requests.push({ url: config.url, timeout: config.timeout });
            return { status: 200, statusText: 'OK', headers: {}, config, data: {} };
        };
        await spatialCalcApi.getTaskStatus('task-1');
        await spatialCalcApi.startCalculation('project-1');
        await projectsApi.importAI('project-1', 'floor-1', null, true, 1, 'replace', null);
        await drawingsApi.upload('project-1', new File(['synthetic'], 'synthetic.pdf'));

        expect(requests.map(request => request.timeout)).toEqual([15000, 0, 0, 600000]);
        expect(requests[0].url).toBe('/api/spatial-calc/tasks/task-1');
        expect(api.defaults.timeout).toBe(0);
    });

    it.each([undefined, 409, 422, 503])('does not notify from the shared handler on a %s failure', async status => {
        rejectRequest(status);
        await expect(spatialCalcApi.getTaskStatus('task-1'))
            .rejects.toThrow('Network Error');
        await vi.dynamicImportSettled();
        expect(mocks.toastError).not.toHaveBeenCalled();
    });

    it('still refreshes an expired session and explains failed authentication', async () => {
        rejectRequest(401);
        const refresh = vi.spyOn(axios, 'post').mockRejectedValue(new Error('Synthetic refresh failure'));
        await expect(spatialCalcApi.getTaskStatus('task-1'))
            .rejects.toThrow('Network Error');
        await vi.dynamicImportSettled();
        expect(refresh).toHaveBeenCalledTimes(1);
        expect(refresh).toHaveBeenCalledWith(expect.stringMatching(/\/api\/auth\/refresh$/), null,
            { withCredentials: true, timeout: 15000 });
        expect(mocks.toastError).toHaveBeenCalledWith('セッションが切れました。再ログインしてください。', { id: 'session-expired' });
    });

    it('shares a failed refresh and allows a new refresh attempt afterwards', async () => {
        rejectRequest(401);
        const refresh = vi.spyOn(axios, 'post')
            .mockRejectedValueOnce(new AxiosError('timeout of 15000ms exceeded', 'ECONNABORTED'))
            .mockResolvedValueOnce({ data: {} });
        const outcomes = await Promise.allSettled([
            spatialCalcApi.getTaskStatus('task-1'),
            spatialCalcApi.getTaskStatus('task-2'),
        ]);
        expect(outcomes.map(result => result.status)).toEqual(['rejected', 'rejected']);
        expect(refresh).toHaveBeenCalledTimes(1);
        expect(refresh.mock.calls[0][2]).toMatchObject({ timeout: 15000 });

        api.defaults.adapter = async config => {
            if (!(config as typeof config & { _retried?: boolean })._retried) {
                throw new AxiosError('Expired session', 'ERR_BAD_REQUEST', config, undefined,
                    { status: 401, statusText: 'Unauthorized', config, headers: {}, data: {} });
            }
            return { status: 200, statusText: 'OK', headers: {}, config, data: { status: 'PENDING' } };
        };
        await expect(spatialCalcApi.getTaskStatus('task-3'))
            .resolves.toEqual({ status: 'PENDING' });
        expect(refresh).toHaveBeenCalledTimes(2);
    });

    it('does not retry indefinitely when the refreshed session is still rejected', async () => {
        rejectRequest(401);
        const refresh = vi.spyOn(axios, 'post').mockResolvedValue({ data: {} });
        await expect(spatialCalcApi.getTaskStatus('task-1'))
            .rejects.toThrow('Network Error');
        expect(refresh).toHaveBeenCalledTimes(1);
    });
});

describe('型枠の区分（面ごと）の読み書き', () => {
    afterEach(() => { api.defaults.adapter = originalAdapter; });

    it('一覧と決まりは /face-classes から読み、同じ場所へまとめて書く（応答の本体を返す）', async () => {
        const requests: Array<{ method?: string; url?: string; data?: unknown }> = [];
        const payload = { revision: 'rev-1', classes: [], presets: [], rules: [], rule_effects: {}, floors: [],
            grid_labels: { X: [], Y: [] }, member_types: [], suggestions: [], preset_by_code: {} };
        api.defaults.adapter = async config => {
            requests.push({ method: config.method, url: config.url, data: config.data && JSON.parse(config.data) });
            return { status: 200, statusText: 'OK', headers: {}, config, data: payload };
        };
        // 保存の本文には、読んだ時点の版（expected_revision）を入れる
        const body = {
            classes: [{ code: 'FERRO_DECK', name: 'フェローデッキ', total: 'separate' as const }],
            rules: [{ id: 'r1', face: 'bottom' as const, class: 'FERRO_DECK', names: ['S15'] }],
            expected_revision: 'rev-1',
        };
        await expect(faceClassesApi.get('project-1')).resolves.toEqual(payload);
        await expect(faceClassesApi.put('project-1', body)).resolves.toEqual(payload);
        expect(requests).toEqual([
            { method: 'get', url: '/api/projects/project-1/face-classes', data: undefined },
            { method: 'put', url: '/api/projects/project-1/face-classes', data: body },
        ]);
    });
});

describe('読取確認の「部材になっていない符号」の読み書き', () => {
    afterEach(() => { api.defaults.adapter = originalAdapter; });

    it('原図は取込元、保存された計算根拠は部材を指定して読み、既定の取込元では指定を省く', async () => {
        const requests: string[] = [];
        api.defaults.adapter = async config => {
            const url = new URL(api.getUri(config), 'http://localhost');
            requests.push(url.pathname + url.search);
            return { status: 200, statusText: 'OK', headers: {}, config, data: {} };
        };
        await readingReviewApi.get('f1');
        await readingReviewApi.get('f1', 's1');
        await calculationDetailApi.memberReasons('p1', 'm1');
        expect(requests).toEqual([
            '/api/floors/f1/reading-review',
            '/api/floors/f1/reading-review?source_id=s1',
            '/api/projects/p1/calculation-reasons?member_id=m1',
        ]);
    });

    it('対象外にする時は理由つきで POST し、戻す時は印の ID で DELETE する（応答の本体を返す）', async () => {
        const requests: Array<{ method?: string; url?: string; data?: unknown }> = [];
        api.defaults.adapter = async config => {
            requests.push({ method: config.method, url: config.url, data: config.data && JSON.parse(config.data) });
            const data = config.method === 'delete' ? { restored: 'd1' } : { dismissed: { id: 'd1' } };
            return { status: 200, statusText: 'OK', headers: {}, config, data };
        };
        const all = { symbol: 'G1A', reason: '鉄骨の部材（型枠の対象外）', all_same_symbol: true };
        const one = { symbol: 'G1A', reason: 'この位置には部材を作らない', all_same_symbol: false, page_x: 0.41234, page_y: 0.5 };
        await expect(readingReviewApi.dismissSymbol('floor-1', all)).resolves.toEqual({ dismissed: { id: 'd1' } });
        await expect(readingReviewApi.dismissSymbol('floor-1', one)).resolves.toEqual({ dismissed: { id: 'd1' } });
        await expect(readingReviewApi.restoreSymbol('floor-1', 'd1')).resolves.toEqual({ restored: 'd1' });
        expect(requests).toEqual([
            { method: 'post', url: '/api/floors/floor-1/reading-review/dismissed', data: all },
            { method: 'post', url: '/api/floors/floor-1/reading-review/dismissed', data: one },
            { method: 'delete', url: '/api/floors/floor-1/reading-review/dismissed/d1', data: undefined },
        ]);
    });
});
