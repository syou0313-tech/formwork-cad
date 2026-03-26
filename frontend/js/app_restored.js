/**
 * app.js - Main Application Entry Point (Refactored)
 *
 * Coordinates modules, handles navigation, and initializes the application.
 */

import { state } from './modules/state.js';
import * as UI from './modules/ui.js';
import * as ProjectManager from './modules/project_manager.js';
import * as DrawingManager from './modules/drawing_manager.js';
import * as EstimationManager from './modules/estimation_manager.js';
import * as MasterDataManager from './modules/master_data_manager.js';

// Global API is already loaded via api.js script tag
// window.api should be available

const app = {
    // Application Initialization
    async init() {
        console.log("App Initializing...");
        try {
            // Visual Debug Indicator
            const debugStatus = document.createElement('div');
            debugStatus.id = 'debug-init-status';
            debugStatus.style.position = 'fixed';
            debugStatus.style.bottom = '10px';
            debugStatus.style.left = '10px';
            debugStatus.style.padding = '5px 10px';
            debugStatus.style.background = 'lime';
            debugStatus.style.color = 'black';
            debugStatus.style.zIndex = '99999';
            debugStatus.style.fontWeight = 'bold';
            debugStatus.innerText = 'INIT SUCCESS';
            document.body.appendChild(debugStatus);

            this.bindEvents();

            // Check for initial actions based on URL or defaults
            // For now, load dashboard or default view
            this.switchView('dashboard');

            console.log("App Initialization Complete");

        } catch (error) {
            console.error("App Init Failed:", error);
            const debugStatus = document.createElement('div');
            debugStatus.id = 'debug-init-error';
            debugStatus.style.position = 'fixed';
            debugStatus.style.bottom = '10px';
            debugStatus.style.right = '10px'; // Right side for error
            debugStatus.style.background = 'red';
            debugStatus.style.color = 'white';
            debugStatus.style.padding = '10px';
            debugStatus.innerText = 'INIT ERROR: ' + error.message;
            document.body.appendChild(debugStatus);
        }
    },

    // Event Binding
    bindEvents() {
        console.log("Binding Events...");

        // Navigation Buttons
        const navBtns = document.querySelectorAll('.nav-btn');
        console.log(`Found ${navBtns.length} navigation buttons`);
        navBtns.forEach(btn => {
            btn.addEventListener('click', (e) => {
                e.preventDefault();
                const viewName = e.currentTarget.dataset.view;
                console.log(`Navigating to: ${viewName}`);
                this.switchView(viewName);
            });
        });

        // Global Action Delegation (data-action)
        document.body.addEventListener('click', (e) => {
            const target = e.target.closest('[data-action]');
            if (!target) return;

            const action = target.dataset.action;
            console.log(`Action triggered: ${action}`);

            // Routing Actions to Managers
            if (this.handleAction(action, target, e)) {
                e.preventDefault();
            }
        });

        // Modal Close
        document.querySelectorAll('.modal-close').forEach(btn => {
            btn.addEventListener('click', () => UI.closeModal());
        });

        // Close modal when clicking outside
        window.addEventListener('click', (e) => {
            const modal = document.getElementById('modal');
            if (e.target === modal) {
                UI.closeModal();
            }
        });
    },

    // View Switching Logic
    switchView(viewName) {
        // Update Nav State
        document.querySelectorAll('.nav-btn').forEach(btn => {
            btn.classList.toggle('active', btn.dataset.view === viewName);
        });

        // Update View Visibility
        document.querySelectorAll('.view').forEach(view => {
            view.classList.remove('active');
        });

        const targetView = document.getElementById(`${viewName}-view`);
        if (targetView) {
            targetView.classList.add('active');

            // Trigger specific view loaders
            this.handleViewLoad(viewName);
        } else {
            console.warn(`View not found: ${viewName}`);
        }
    },

    // View Specific Loading Logic
    handleViewLoad(viewName) {
        switch (viewName) {
            case 'projects':
                ProjectManager.loadProjects();
                break;
            case 'estimations':
                // Load projects into select dropdown if needed
                if (document.getElementById('project-select')) {
                    // We might need a helper to load projects for dropdown
                    // Or ProjectManager has a simplified getter
                    ProjectManager.loadProjects(); // This loads the list, maybe not strict enough for dropdown
                }
                break;
            case 'masters':
                // Load default tab (Materials)
                MasterDataManager.loadMaterials();
                break;
            case 'drawing-review':
                // Drawing review might need setup
                break;
        }
    },

    // Action Handler Router
    handleAction(action, target, event) {
        // Project Actions
        if (action === 'showProjectForm') return ProjectManager.showProjectForm();
        if (action === 'deleteProject') return ProjectManager.deleteProject(target.dataset.id);

        // Estimation Actions
        if (action === 'showEstimationForm') return EstimationManager.showEstimationForm(state.currentProjectId); // Check args
        if (action === 'loadEstimations') return EstimationManager.loadEstimations(target.value);

        // Master Data Actions
        if (action === 'showMaterialForm') return MasterDataManager.showMaterialForm();
        if (action === 'showLaborForm') return MasterDataManager.showLaborForm();
        if (action === 'showConcreteForm') return MasterDataManager.showConcreteForm();
        if (action === 'showFormworkTypeForm') return MasterDataManager.showFormworkTypeForm();
        if (action === 'showLaborProductivityForm') return MasterDataManager.showLaborProductivityForm();

        // Modal Actions
        if (action === 'closeModal') {
            UI.closeModal();
            return true;
        }

        console.warn(`Unknown action: ${action}`);
        return false;
    },

    // Legacy / Shared Helpers (Delegated to UI)
    showToast: UI.showToast,
    showModal: UI.showModal,
    closeModal: UI.closeModal,

    // Exposed Managers for temporary compatibility
    ProjectManager,
    DrawingManager,
    EstimationManager,
    MasterDataManager,

    // explicit delegations for legacy inline calls or unrefactored HTML
    toggleFormworkAccordion: (id) => MasterDataManager.toggleFormworkAccordion(id),
    submitCompositionInline: (id) => MasterDataManager.submitCompositionInline(id),
    deleteComposition: (id) => MasterDataManager.deleteComposition(id),

    // Estimation delegations
    calculateConcreteVolume: () => EstimationManager.calculateConcreteVolume(),
    submitConcreteCalculation: () => EstimationManager.submitConcreteCalculation(),

    // State accessors if needed
    get materials() { return MasterDataManager.materials; }, // or similar if MasterDataManager exposes it
    get formworkTypes() { return MasterDataManager.formworkTypes; }
};

// Expose app to window for legacy inline calls
window.app = app;

// Auto-init on load
// Check readyState to ensure it runs even if loaded late
if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', () => app.init());
} else {
    app.init();
}

export default app;
