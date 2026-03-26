/**
 * Simple Centralized State Management (Redux-lite pattern)
 * Single Source of Truth for the application.
 */

export const Store = {
    state: {
        user: { name: 'Guest' },
        currentProject: null,
        masterData: {
            materials: [],
            laborCosts: []
        },
        ui: {
            isLoading: false,
            activeModule: null
        },
        // Digital Takeoff Persistence
        canvasData: {
            pages: {}, // pageNum -> { objects, viewport }
            calibration: null, // ratio
            activePdfBuffer: null, // Persistence: PDF ArrayBuffer
            activePdfName: null
        },
        // Phase 12: Knowledge Base
        projectSpecs: {
            concrete_strength: [],
            finishes: [],
            notes: []
        }
    },

    listeners: new Set(),

    init() {
        console.log("[Store] Initialized");
        // Persist/Restore logic could go here
    },

    /**
     * Get a deep copy of state (or specific selector)
     */
    get(selectorFn) {
        if (!selectorFn) return this.state;
        return selectorFn(this.state);
    },

    /**
     * Update state and notify listeners
     * @param {Function} updaterFn (currentState) => newStatePartial
     */
    update(updaterFn) {
        const updates = updaterFn(this.state);
        this.state = { ...this.state, ...updates };
        this.notify();
        console.groupCollapsed("[Store] State Updated");
        console.log("Updates:", updates);
        console.log("New State:", this.state);
        console.groupEnd();
    },

    /**
     * Subscribe to changes
     * @param {Function} callback 
     * @returns {Function} unsubscribe function
     */
    subscribe(callback) {
        this.listeners.add(callback);
        return () => this.listeners.delete(callback);
    },

    notify() {
        this.listeners.forEach(cb => cb(this.state));
    }
};
