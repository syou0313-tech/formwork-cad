
import { state } from './state.js';
import * as UI from './ui.js';

// ==========================================
// Phase 6: Integrated Knowledge Master Manager
// "The Core" Logic
// ==========================================

export const KnowledgeManager = {

    // Initialize (Load from API or Storage)
    async init() {
        console.log("KnowledgeManager: Initializing...");
        // TODO: Load from API. For now, seed with dummy data if empty.
        if (!state.masterRegistry || Object.keys(state.masterRegistry).length === 0) {
            this.seedDefaultKnowledge();
        }
    },

    // ----------------------------------------------------
    // Core Entity Management
    // ----------------------------------------------------

    /**
     * Creates or Updates a Knowledge Element (The Core)
     * @param {string} id - Unique Key (e.g., "Wall_RC_Std")
     * @param {object} data - The Entity Object (Tags, Layers)
     */
    saveElement(id, data) {
        if (!id) {
            console.error("KnowledgeManager: saveElement requires an ID");
            return;
        }

        // Deep merge or overwrite? For now, simple overwrite/assign
        // Ensure structure
        const element = {
            id: id,
            name: data.name || "名称未設定",
            tags: data.tags || [],

            // Layer 1: Recognition
            recognition: data.recognition || { pattern: "" },

            // Layer 2: Assembly (Method)
            assembly: data.assembly || { components: [] },

            // Layer 3: Price (Cost)
            price: data.price || { unit_price: 0 },

            updatedAt: new Date().toISOString()
        };

        // Save to Registry
        state.masterRegistry[id] = element;
        console.log(`KnowledgeManager: Saved Element [${id}]`, element);

        // Persist (Mock)
        this.saveToStorage();

        UI.showToast(`マスタ "${element.name}" を保存しました`);
    },

    getElement(id) {
        return state.masterRegistry[id];
    },

    getAllElements() {
        return Object.values(state.masterRegistry);
    },

    deleteElement(id) {
        if (state.masterRegistry[id]) {
            delete state.masterRegistry[id];
            this.saveToStorage();
            UI.showToast(`マスタ [${id}] を削除しました`);
        }
    },

    // ----------------------------------------------------
    // Inference Engine (The "Brain")
    // ----------------------------------------------------

    /**
     * Finds the best matching element for a given raw input
     * @param {string} rawText - e.g., "W20"
     * @returns {object|null} - The matched element or null
     */
    findMatchingElement(rawText) {
        if (!rawText) return null;

        const elements = this.getAllElements();
        let bestMatch = null;
        let matchScore = 0; // 0: No match, 1: Partial, 2: Regex/Exact

        for (const el of elements) {
            const pattern = (el.recognition && el.recognition.pattern);
            if (!pattern) continue;

            try {
                // 1. Exact Match (Highest Priority)
                if (rawText === pattern) {
                    return el; // Immediate return for exact match
                }

                // 2. Regex Match
                const regex = new RegExp(pattern);
                if (regex.test(rawText)) {
                    // Prefer longer pattern matches (specificity)
                    if (matchScore < 2 || pattern.length > ((bestMatch && bestMatch.recognition && bestMatch.recognition.pattern && bestMatch.recognition.pattern.length) || 0)) {
                        bestMatch = el;
                        matchScore = 2;
                    }
                    continue;
                }

                // 3. Partial Match (Fallback)
                if (rawText.includes(pattern)) {
                    if (matchScore < 1) {
                        bestMatch = el;
                        matchScore = 1;
                    }
                }

            } catch (e) {
                console.warn(`Invalid Regex in element [${el.id}]: ${pattern}`, e);
            }
        }

        return bestMatch;
    },

    // ----------------------------------------------------
    // Persistence (Mock / LocalStorage)
    // ----------------------------------------------------

    saveToStorage() {
        localStorage.setItem('gemini_knowledge_master_v1', JSON.stringify(state.masterRegistry));
    },

    loadFromStorage() {
        const data = localStorage.getItem('gemini_knowledge_master_v1');
        if (data) {
            state.masterRegistry = JSON.parse(data);
        }
    },

    // ----------------------------------------------------
    // Seeding (Default Knowledge)
    // ----------------------------------------------------
    seedDefaultKnowledge() {
        this.loadFromStorage();
        if (Object.keys(state.masterRegistry).length > 0) return;

        console.log("Seeding default knowledge...");

        this.saveElement("wall_rc_std", {
            name: "一般RC壁",
            tags: ["wall", "rc", "general"],
            recognition: { pattern: "W" }, // Matches "W12", "W15" etc.
            assembly: {
                methodName: "在来工法(金物)",
                components: [
                    { name: "コンパネ(12mm)", factor: 1.05 },
                    { name: "縦バタ(パイプ)", factor: 1.8 }, // m/m2 ?
                    { name: "フォームタイ", factor: 2.0 }   // pcs/m2
                ]
            },
            price: { unit_price: 3500 }
        });

        this.saveElement("column_rc_square", {
            name: "角柱(RC)",
            tags: ["column", "rc", "square"],
            recognition: { pattern: "C" }, // Matches "C1", "C2"
            assembly: {
                methodName: "柱クランプ工法",
                components: [
                    { name: "コンパネ(12mm)", factor: 1.0 },
                    { name: "セパレーター", factor: 4.0 },
                    { name: "柱クランプ", factor: 0.5 }
                ]
            },
            price: { unit_price: 4500 }
        });
    }
};
