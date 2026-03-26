// API通信を担当するモジュール
const API_BASE_URL = 'http://localhost:8000/api';

const api = {
    // プロジェクト関連
    async getProjects() {
        const response = await fetch(`${API_BASE_URL}/projects/`);
        return await response.json();
    },

    async createProject(data) {
        const response = await fetch(`${API_BASE_URL}/projects/`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data)
        });
        return await response.json();
    },

    async updateProject(id, data) {
        const response = await fetch(`${API_BASE_URL}/projects/${id}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data)
        });
        return await response.json();
    },

    async deleteProject(id) {
        await fetch(`${API_BASE_URL}/projects/${id}`, {
            method: 'DELETE'
        });
    },

    // 積算データ関連
    async getEstimations(projectId) {
        const response = await fetch(`${API_BASE_URL}/projects/${projectId}/estimations`);
        return await response.json();
    },

    async createEstimation(projectId, data) {
        const response = await fetch(`${API_BASE_URL}/projects/${projectId}/estimations`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data)
        });
        return await response.json();
    },

    async getEstimation(id) {
        const response = await fetch(`${API_BASE_URL}/estimations/${id}`);
        return await response.json();
    },

    async createEstimationItem(estimationId, data) {
        const response = await fetch(`${API_BASE_URL}/estimations/${estimationId}/items`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data)
        });
        return await response.json();
    },

    async updateEstimationItem(estimationId, itemId, data) {
        const response = await fetch(`${API_BASE_URL}/estimations/${estimationId}/items/${itemId}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data)
        });
        return await response.json();
    },

    async deleteEstimationItem(estimationId, itemId) {
        await fetch(`${API_BASE_URL}/estimations/${estimationId}/items/${itemId}`, {
            method: 'DELETE'
        });
    },

    // 材料マスタ関連
    async getMaterials() {
        const response = await fetch(`${API_BASE_URL}/materials/`);
        return await response.json();
    },

    async createMaterial(data) {
        const response = await fetch(`${API_BASE_URL}/materials/`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data)
        });
        return await response.json();
    },

    async updateMaterial(id, data) {
        const response = await fetch(`${API_BASE_URL}/materials/${id}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data)
        });
        return await response.json();
    },

    async deactivateMaterial(id) {
        await fetch(`${API_BASE_URL}/materials/${id}`, {
            method: 'DELETE'
        });
    },

    async seedMaterials() {
        const response = await fetch(`${API_BASE_URL}/materials/seed`, {
            method: 'POST'
        });
        return await response.json();
    },

    // 労務単価マスタ関連
    async getLaborTypes() {
        const response = await fetch(`${API_BASE_URL}/labor-types/`);
        return await response.json();
    },

    async createLaborType(data) {
        const response = await fetch(`${API_BASE_URL}/labor-types/`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data)
        });
        return await response.json();
    },

    async updateLaborType(id, data) {
        const response = await fetch(`${API_BASE_URL}/labor-types/${id}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data)
        });
        return await response.json();
    },

    async deactivateLaborType(id) {
        await fetch(`${API_BASE_URL}/labor-types/${id}`, {
            method: 'DELETE'
        });
    },

    // 積算計算関連
    async calculateEstimation(estimationId, data = {}) {
        const response = await fetch(`${API_BASE_URL}/estimations/${estimationId}/calculate`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data)
        });
        return await response.json();
    },

    // 型枠工事専用機能
    // 型枠部位タイプ
    async getFormworkTypes() {
        const response = await fetch(`${API_BASE_URL}/formwork/formwork-types`);
        return await response.json();
    },

    async getLaborProductivities() {
        const response = await fetch(`${API_BASE_URL}/formwork/labor-productivities`);
        return await response.json();
    },

    async createLaborProductivity(data) {
        const response = await fetch(`${API_BASE_URL}/formwork/labor-productivities`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data)
        });
        return await response.json();
    },

    async deleteLaborProductivity(id) {
        await fetch(`${API_BASE_URL}/formwork/labor-productivities/${id}`, {
            method: 'DELETE'
        });
    },

    async createFormworkType(data) {
        const response = await fetch(`${API_BASE_URL}/formwork/formwork-types`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data)
        });
        return await response.json();
    },

    async updateFormworkType(id, data) {
        const response = await fetch(`${API_BASE_URL}/formwork/formwork-types/${id}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data)
        });
        return await response.json();
    },

    async deleteFormworkType(id) {
        await fetch(`${API_BASE_URL}/formwork/formwork-types/${id}`, {
            method: 'DELETE'
        });
    },

    async updateLaborProductivity(id, data) {
        const response = await fetch(`${API_BASE_URL}/formwork/labor-productivities/${id}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data)
        });
        return await response.json();
    },

    async calculateFormworkArea(data) {
        const response = await fetch(`${API_BASE_URL}/formwork/calculate-area`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data)
        });
        return await response.json();
    },

    async initializeFormworkData() {
        const response = await fetch(`${API_BASE_URL}/formwork/initialize`, {
            method: 'POST'
        });
        return await response.json();
    },

    async getMaterialReuseHistory(materialId) {
        const response = await fetch(`${API_BASE_URL}/materials/${materialId}/reuse-history`);
        return await response.json();
    },

    async createMaterialReuseHistory(data) {
        const response = await fetch(`${API_BASE_URL}/material-reuse-history`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data)
        });
        return await response.json();
    },

    // コンクリート種別マスタ関連
    async getConcreteTypes() {
        const response = await fetch(`${API_BASE_URL}/concrete/`);
        return await response.json();
    },

    async createConcreteType(data) {
        const response = await fetch(`${API_BASE_URL}/concrete/`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data)
        });
        return await response.json();
    },

    async updateConcreteType(id, data) {
        const response = await fetch(`${API_BASE_URL}/concrete/${id}`, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data)
        });
        return await response.json();
    },

    async deleteConcreteType(id) {
        await fetch(`${API_BASE_URL}/concrete/${id}`, {
            method: 'DELETE'
        });
    },

    async seedConcreteTypes() {
        const response = await fetch(`${API_BASE_URL}/concrete/seed`, {
            method: 'POST'
        });
        return await response.json();
    },
    // コンクリート体積計算
    async calculateConcreteVolume(data) {
        const response = await fetch(`${API_BASE_URL}/concrete/calculate-volume`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data)
        });
        if (!response.ok) throw new Error('Calculation failed');
        return response.json();
    },

    // 型枠構成マスタ (材料分解)
    async getFormworkCompositions(typeId) {
        const response = await fetch(`${API_BASE_URL}/formwork/formwork-compositions?formwork_type_id=${typeId}`);
        if (!response.ok) throw new Error('Failed to fetch compositions');
        return response.json();
    },

    async createFormworkComposition(data) {
        const response = await fetch(`${API_BASE_URL}/formwork/formwork-compositions`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data)
        });
        if (!response.ok) throw new Error('Failed to create composition');
        return response.json();
    },

    async deleteFormworkComposition(id) {
        const response = await fetch(`${API_BASE_URL}/formwork/formwork-compositions/${id}`, {
            method: 'DELETE'
        });
        if (!response.ok) throw new Error('Failed to delete composition');
        return true;
    },

    async calculateBreakdown(data) {
        const response = await fetch(`${API_BASE_URL}/formwork/calculate-breakdown`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data)
        });
        if (!response.ok) throw new Error('Breakdown calculation failed');
        return response.json();
    },

    // PDF解析 (AI積算)
    // 複数ファイル対応
    async analyzePdf(files) {
        const formData = new FormData();
        // filesが配列か単体かに対応
        if (files instanceof FileList || Array.isArray(files)) {
            for (let i = 0; i < files.length; i++) {
                formData.append('files', files[i]);
            }
        } else {
            formData.append('files', files);
        }

        const response = await fetch(`${API_BASE_URL}/analyze-pdf`, {
            method: 'POST',
            body: formData
        });

        if (!response.ok) {
            const error = await response.json();
            throw new Error(error.detail || '解析に失敗しました');
        }

        return await response.json();
    }
};
