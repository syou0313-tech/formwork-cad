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
import * as KnowledgeManager from './modules/knowledge_manager.js'; // Phase 6: Knowledge Master
import { CanvasManager } from './modules/canvas_core.js'; // Phase 7: Digital Takeoff (Renamed)
import { QuotationManager } from './modules/quotation_manager.js'; // Phase 5

// Global API is already loaded via api.js script tag
// window.api should be available

const app = {
    // Expose state for debugging and global access
    state: state,

    // Application Initialization
    async init() {
        console.log("App Initializing...");
        try {
            this.bindEvents();

            // Check for initial actions based on URL or defaults
            // For now, load dashboard or default view
            // Phase 6: Core Knowledge Init
            await KnowledgeManager.KnowledgeManager.init();

            this.switchView('dashboard');

            console.log("App Initialization Complete");

        } catch (error) {
            console.error("App Init Failed:", error);
            UI.showToast('App Init Failed: ' + error.message, 'error');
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

        // Trigger Generic File Input
        // Note: handleAction preventsDefault, but for file input trigger, we might need to be careful
        // The button click triggers the input click. Input click should NOT be prevented.
        // But the button click itself is prevented?
        // Actually, preventing default on the BUTTON is fine if we manually click() the input.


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
    async handleViewLoad(viewName) {
        switch (viewName) {
            case 'projects':
                ProjectManager.loadProjects();
                break;
            case 'estimations':
                // Load projects into select dropdown if needed
                if (document.getElementById('project-select')) {
                    await ProjectManager.loadProjects(); // Ensure projects are loaded
                    // Restore selection if state exists
                    if (state.currentProjectId) {
                        document.getElementById('project-select').value = state.currentProjectId;
                        // Also trigger loadEstimations to show data
                        EstimationManager.loadEstimations();
                    }
                }
                break;
            case 'masters':
                // Load Master Data View (Tabbed)
                MasterDataManager.showMastersView();
                break;
            case 'digital-takeoff':
                // Phase 7: Initialize Canvas
                CanvasManager.init();
                break;
            case 'drawing-review':
                // Drawing review might need setup
                break;
            case 'pdf-analysis':
                const pdfContainer = document.getElementById('pdf-analysis-view');
                if (pdfContainer && window.components && window.components.pdfUploadForm) {
                    pdfContainer.innerHTML = window.components.pdfUploadForm();

                    // Attach Event Listeners for Drag & Drop
                    const form = document.getElementById('pdf-upload-form');
                    const fileInput = document.getElementById('pdf-file-input');

                    if (form) {
                        ['dragover', 'dragleave', 'drop'].forEach(eventName => {
                            form.addEventListener(eventName, (e) => {
                                e.preventDefault();
                                e.stopPropagation();
                            }, false);
                        });

                        form.addEventListener('dragover', () => form.classList.add('dragover'));
                        form.addEventListener('dragleave', () => form.classList.remove('dragover'));
                        form.addEventListener('drop', (e) => {
                            form.classList.remove('dragover');
                            if (e.dataTransfer && e.dataTransfer.files) {
                                // Delegate to a handler (Mocking implementation or calling manager)
                                UI.showToast(`Dropped ${e.dataTransfer.files.length} file(s). (Preview)`);
                                // app.handleFileDrop(e); // Implementation pending in future steps
                            }
                        });
                    }

                    // Attach change listener for file input
                    if (fileInput) {
                        fileInput.addEventListener('change', (e) => {
                            if (e.target.files.length > 0) {
                                UI.showToast(`Selected ${e.target.files.length} file(s). (Preview)`);
                            }
                        });
                    }
                }
                break;
        }
    },

    // Action Handler Router
    handleAction(action, target, event) {
        // Project Actions
        if (action === 'showProjectForm') return ProjectManager.showProjectForm();
        if (action === 'deleteProject') return ProjectManager.deleteProject(target.dataset.id);
        if (action === 'selectProject') return ProjectManager.selectProject(target.dataset.id);

        // Estimation Actions
        if (action === 'showEstimationForm') return EstimationManager.showEstimationForm(state.currentProjectId); // Check args
        if (action === 'loadEstimations') return EstimationManager.loadEstimations(target.value);

        // Master Data Actions
        if (action === 'showMaterialForm') return MasterDataManager.showMaterialForm();
        if (action === 'switchView') return this.switchView(target.dataset.params || params);
        if (action === 'switchMasterTab') return MasterDataManager.showMastersView(state.currentMasterTab = (target.dataset.params || params).replace(/'/g, ''));
        if (action === 'showConcreteForm') return MasterDataManager.showConcreteForm();
        if (action === 'showFormworkTypeForm') return MasterDataManager.showFormworkTypeForm();
        if (action === 'showLaborProductivityForm') return MasterDataManager.showLaborProductivityForm();

        // Drawing Actions
        if (action === 'showPanelLayoutSimulator') return DrawingManager.showPanelLayoutSimulator(target.dataset.params);
        if (action === 'showFormworkCalculator') return DrawingManager.showFormworkCalculator(target.dataset.params || 1);
        if (action === 'runPanelSimulation') return DrawingManager.runPanelSimulation();
        if (action === 'saveLayoutResult') return DrawingManager.saveLayoutResult();

        // Quotation Actions (Phase 5)
        if (action === 'saveQuotation') return QuotationManager.saveQuotation();
        if (action === 'generateQuotationPDF') return QuotationManager.generatePDF();
        if (action === 'updateQuotationPrice') {
            const [index, price] = target.dataset.params.split(',');
            return QuotationManager.updateItemPrice(index, price);
        }
        if (action === 'createQuotation') {
            app.switchView('quotations'); // Switch view first
            return QuotationManager.createFromEstimation(target.dataset.params);
        }

        // Modal Actions
        if (action === 'closeModal') {
            UI.closeModal();
            return true;
        }

        // UI Helper Actions
        if (action === 'triggerFileInput') {
            const inputId = target.dataset.params;
            const input = document.getElementById(inputId);
            if (input) input.click();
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
    submitCompositionInline: (id) => MasterDataManager.submitCompositionInline(id),
    deleteComposition: (id) => MasterDataManager.deleteComposition(id),

    // Drawing delegations
    showFormworkCalculator: (id) => DrawingManager.showFormworkCalculator(id),
    showPanelLayoutSimulator: (id) => DrawingManager.showPanelLayoutSimulator(id),
    runPanelSimulation: () => DrawingManager.runPanelSimulation(),
    saveLayoutResult: () => DrawingManager.saveLayoutResult(),

    // Estimation delegations
    calculateConcreteVolume: () => EstimationManager.calculateConcreteVolume(),
    submitConcreteCalculation: () => EstimationManager.submitConcreteCalculation(),
    selectEstimation: (id) => {
        app.switchView('estimations');
        return EstimationManager.selectEstimation(id);
    },

    // State accessors if needed
    // get materials() { return state.materials; },
    // get formworkTypes() { return state.formworkTypes; }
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

// Global Error Handler (Robustness)
window.onerror = function (message, source, lineno, colno, error) {
    console.error('Global Error Caught:', message, error);
    // Avoid showing toast for resizing errors or minor issues if needed, but for now show all critical ones
    if (UI && UI.showToast) {
        UI.showToast(`System Error: ${message}`, 'error');
    }
    return false; // Let default handler run too
};

export default app;
