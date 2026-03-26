/**
 * Estimation Service
 * Handles Data Persistence via File Upload API
 */

// Determine API Base URL dynamically or hardcode for prototype
const API_BASE = 'http://localhost:8000/api';

export const EstimationService = {
    /**
     * Save Canvas Data to Server (as a JSON file)
     * @param {number} projectId 
     * @param {Object} data 
     */
    async saveCanvasData(projectId, data) {
        if (!projectId) throw new Error("Project ID required");

        console.log("[EstimationService] Saving data for project:", projectId);

        // 1. Create a JSON Blob
        const jsonStr = JSON.stringify(data, null, 2);
        // Filename includes timestamp to be unique (or we overwrite if logic supports, but API inserts new row)
        // Let's use a fixed prefix: "canvas_takeoff_current.json"
        // Wait, if I upload same filename, does it overwrite? It creates a new ID.
        // We should add a timestamp to keep history, but for loading we pick the latest.
        const filename = `canvas_takeoff_${Date.now()}.json`;

        const blob = new Blob([jsonStr], { type: 'application/json' });
        const file = new File([blob], filename, { type: 'application/json' });

        // 2. Prepare FormData
        const formData = new FormData();
        formData.append('file', file);

        // 3. Upload (POST)
        const response = await fetch(`${API_BASE}/projects/${projectId}/files`, {
            method: 'POST',
            body: formData
        });

        if (!response.ok) {
            const err = await response.json();
            throw new Error(err.detail || "Upload failed");
        }

        const result = await response.json();
        console.log("[EstimationService] Saved:", result);
        return result;
    },

    /**
     * Load Latest Canvas Data
     * @param {number} projectId 
     */
    async loadCanvasData(projectId) {
        if (!projectId) return null;

        // 1. Get File List
        const listResp = await fetch(`${API_BASE}/projects/${projectId}/files`);
        if (!listResp.ok) throw new Error("Failed to fetch file list");

        const files = await listResp.json();

        // 2. Find JSON files related to takeoff
        const takeoffFiles = files.filter(f =>
            f.filename.endsWith('.json') && f.filename.includes('canvas_takeoff_')
        );

        if (takeoffFiles.length === 0) return null;

        // 3. Sort by ID descend (Assuming larger ID = newer) or created_at
        takeoffFiles.sort((a, b) => b.id - a.id);

        const latestFile = takeoffFiles[0];
        console.log("[EstimationService] Loading latest file:", latestFile.filename);

        // 4. Download Content
        const dlResp = await fetch(`${API_BASE}/files/${latestFile.id}/download`);
        if (!dlResp.ok) {
            throw new Error("Failed to download file content");
        }
        const jsonData = await dlResp.json();
        return jsonData;
    },

    /**
      * Save Quotation Snapshot to DB
      * @param {number} projectId 
      * @param {Array} items - List of items from View
      * @returns {Promise<number>} - Created Estimation ID
      */
    async saveQuotationSnapshot(projectId, items) {
        if (!projectId) throw new Error("Project ID required");

        const name = `見積 ${new Date().toLocaleString('ja-JP')}`;

        // 1. Create Estimation Header
        const estResp = await fetch(`${API_BASE}/projects/${projectId}/estimations`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ name: name, status: 'confirmed' })
        });

        if (!estResp.ok) throw new Error("Failed to create estimation record");
        const estimation = await estResp.json();

        // 2. Add Items in Parallel
        const promises = items.map(item => {
            const body = {
                item_type: 'material', // Default, logic could be more complex
                name: item.label,
                quantity: item.value,
                unit: item.unit,
                unit_price: item.unitPrice,
                amount: item.cost,
                remarks: item.materialName
            };

            return fetch(`${API_BASE}/estimations/${estimation.id}/items`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body)
            });
        });

        await Promise.all(promises);
        console.log(`[EstimationService] Snapshot saved. ID: ${estimation.id}`);
        return estimation.id;
    }
};
