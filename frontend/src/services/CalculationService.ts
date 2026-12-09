import { api, spatialCalcApi } from './api';
import { CalculationResult } from '@/types';

// 積算モード定義
export type CalculationMode = 'standard' | 'net' | 'diff';

export const CalculationService = {
    getCalculation: async (
        projectId: string,
        mode: CalculationMode = 'standard'
    ): Promise<CalculationResult> => {
        const response = await api.get<CalculationResult | {
            project_id: string;
            standard: CalculationResult;
            net: CalculationResult;
            difference: { formwork_area: number };
        }>(
            `/api/projects/${projectId}/calculation?mode=${mode}`
        );
        const report = response.data;
        if ('standard' in report) {
            return {
                ...report.standard,
                project_id: report.project_id,
                modeComparison: {
                    netArea: report.net.total_formwork_area,
                    difference: report.difference.formwork_area,
                },
            };
        }
        return report;
    },

    recalculate: async (projectId: string): Promise<void> => {
        await api.post(`/api/projects/${projectId}/calculation/recalc`);
    },

    // New Async Calculation Method
    startCalculationWithPolling: async (
        projectId: string,
        onProgress?: (status: string) => void
    ): Promise<unknown> => {
        // 1. Start Task
        const { task_id } = await spatialCalcApi.startCalculation(projectId);

        // 2. Poll Status
        const pollInterval = 2000; // 2 seconds

        return new Promise((resolve, reject) => {
            const checkStatus = async () => {
                try {
                    const task = await spatialCalcApi.getTaskStatus(task_id);
                    if (onProgress) onProgress(task.status);

                    if (task.status === 'COMPLETED') {
                        resolve(task.result);
                    } else if (task.status === 'FAILED') {
                        reject(new Error(task.error || 'Calculation failed'));
                    } else {
                        // Continue polling
                        setTimeout(checkStatus, pollInterval);
                    }
                } catch (err) {
                    reject(err);
                }
            };
            checkStatus();
        });
    }
};
