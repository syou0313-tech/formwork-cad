import axios, { AxiosError } from 'axios';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { api, drawingsApi, projectsApi, spatialCalcApi } from './api';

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

    it('bounds only status polling to 15 seconds without changing other API timeouts', async () => {
        const requests: Array<{ url?: string; timeout?: number }> = [];
        api.defaults.adapter = async config => {
            requests.push({ url: config.url, timeout: config.timeout });
            return { status: 200, statusText: 'OK', headers: {}, config, data: {} };
        };
        await spatialCalcApi.getTaskStatus('task-1', { suppressErrorToast: true });
        await spatialCalcApi.startCalculation('project-1');
        await projectsApi.importAI('project-1', 'floor-1', null, true, 1, 'replace', null);
        await drawingsApi.upload('project-1', new File(['synthetic'], 'synthetic.pdf'));

        expect(requests.map(request => request.timeout)).toEqual([15000, 0, 0, 600000]);
        expect(requests[0].url).toBe('/api/spatial-calc/tasks/task-1');
        expect(api.defaults.timeout).toBe(0);
    });

    it('keeps the default global error notification for existing callers', async () => {
        rejectRequest();
        await expect(spatialCalcApi.getTaskStatus('task-1')).rejects.toThrow('Network Error');
        await vi.dynamicImportSettled();
        expect(mocks.toastError).toHaveBeenCalledWith('System Error: Network Error');
    });

    it.each([undefined, 503])('lets the import card explain a %s polling failure without a second error toast', async status => {
        rejectRequest(status);
        await expect(spatialCalcApi.getTaskStatus('task-1', { suppressErrorToast: true }))
            .rejects.toThrow('Network Error');
        await vi.dynamicImportSettled();
        expect(mocks.toastError).not.toHaveBeenCalled();
    });

    it('still refreshes an expired session and explains failed authentication', async () => {
        rejectRequest(401);
        const refresh = vi.spyOn(axios, 'post').mockRejectedValue(new Error('Synthetic refresh failure'));
        await expect(spatialCalcApi.getTaskStatus('task-1', { suppressErrorToast: true }))
            .rejects.toThrow('Network Error');
        await vi.dynamicImportSettled();
        expect(refresh).toHaveBeenCalledTimes(1);
        expect(refresh).toHaveBeenCalledWith(expect.stringMatching(/\/api\/auth\/refresh$/), null,
            { withCredentials: true, timeout: 15000 });
        expect(mocks.toastError).toHaveBeenCalledWith('セッションが切れました。再ログインしてください。');
    });

    it('shares a failed refresh and allows a new refresh attempt afterwards', async () => {
        rejectRequest(401);
        const refresh = vi.spyOn(axios, 'post')
            .mockRejectedValueOnce(new AxiosError('timeout of 15000ms exceeded', 'ECONNABORTED'))
            .mockResolvedValueOnce({ data: {} });
        const outcomes = await Promise.allSettled([
            spatialCalcApi.getTaskStatus('task-1', { suppressErrorToast: true }),
            spatialCalcApi.getTaskStatus('task-2', { suppressErrorToast: true }),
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
        await expect(spatialCalcApi.getTaskStatus('task-3', { suppressErrorToast: true }))
            .resolves.toEqual({ status: 'PENDING' });
        expect(refresh).toHaveBeenCalledTimes(2);
    });

    it('does not retry indefinitely when the refreshed session is still rejected', async () => {
        rejectRequest(401);
        const refresh = vi.spyOn(axios, 'post').mockResolvedValue({ data: {} });
        await expect(spatialCalcApi.getTaskStatus('task-1', { suppressErrorToast: true }))
            .rejects.toThrow('Network Error');
        expect(refresh).toHaveBeenCalledTimes(1);
    });
});
