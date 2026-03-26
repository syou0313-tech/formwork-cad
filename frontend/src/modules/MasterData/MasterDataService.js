/**
 * Master Data Service
 * Handles fetching and caching of master data (Materials, Labors, etc.)
 */
import { Store } from '../../core/Store.js';

const API_BASE = 'http://localhost:8000/api';

export const MasterDataService = {

    /**
     * Fetch all master data and update Store
     * Can be called at app startup
     */
    async fetchAll() {
        console.log("[MasterDataService] Fetching all master data...");
        try {
            const [materials, labors] = await Promise.all([
                this.fetchMaterials(),
                this.fetchLaborTypes()
            ]);

            Store.update(state => ({
                masterData: {
                    materials: materials,
                    laborCosts: labors // Map to Store structure
                }
            }));

            console.log(`[MasterDataService] Loaded ${materials.length} materials and ${labors.length} labor types.`);
            return true;

        } catch (error) {
            console.error("[MasterDataService] Failed to load master data:", error);
            return false;
        }
    },

    async fetchMaterials() {
        const res = await fetch(`${API_BASE}/materials?active_only=true&limit=1000`);
        if (!res.ok) throw new Error("Failed to fetch materials");
        return await res.json();
    },

    async fetchLaborTypes() {
        const res = await fetch(`${API_BASE}/labor-types?active_only=true&limit=1000`);
        if (!res.ok) throw new Error("Failed to fetch labor types");
        return await res.json();
    },

    /**
     * Helper to find unit price by approximate name match or category
     * This is a "fuzzy" matcher for the Phase 5 prototype
     * @param {string} category - 'wall', 'column', etc.
     * @param {string} label - User user label
     */
    findUnitPrice(category, label) {
        // Implement logic to map Canvas objects to Master Data
        // For now, we will use a simplified mapping strategy:
        // 1. Look for Material with name containing category (e.g. "コンパネ" for Wall?)
        // 2. Or use hardcoded fallback based on real market rates if not found in DB

        // MVP Strategy:
        // Use standard unit prices per square meter (Formwork Composition)
        // Access Store
        const state = Store.get(s => s);
        // ... Logic to be implemented in Step 3
        return 0;
    }
};
