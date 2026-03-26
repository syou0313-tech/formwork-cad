
// Application State
export const state = {
    currentView: 'dashboard',
    currentProjectId: null,
    currentEstimationId: null,

    // Data Stores
    projects: [],
    formworkTypes: [],
    laborTypes: [],
    concretes: [],
    materials: [],          // Added: Material Master
    laborProductivities: [], // Added: Productivity Master
    currentCompositions: [], // Added: Formwork Compositions
    quotations: [],         // Added: Quotations List
    currentQuotation: null, // Added: Currently editing quotation

    // Canvas / Visualization State
    currentDrawing: null,
    fwDrawingContext: null, // Canvas context wrapper

    // Phase 6: Integrated Knowledge Master (Core & Layers)
    masterRegistry: [],     // The Core Entities ("What is this?")
    extractionRules: [],    // Layer 1: Recognition Rules (Pattern matching)
    assemblies: [],         // Layer 2: Construction Methods (How to build)
    matchCache: {},         // Cache for Inference Engine results

    // Workflow State
    workflow: {
        steps: [
            { id: 1, name: 'プロジェクト選択', view: 'dashboard', completed: false },
            { id: 2, name: '図面登録・補正', view: 'pdf-analysis', completed: false },
            { id: 3, name: '型枠拾い出し', view: 'drawing-review', completed: false },
            { id: 4, name: '積算作成', view: 'estimations', completed: false },
            { id: 5, name: '見積作成', view: 'quotations', completed: false }
        ],
        currentStep: 1
    }
};

export function resetState() {
    state.currentProjectId = null;
    state.currentEstimationId = null;
    state.currentDrawing = null;
}
