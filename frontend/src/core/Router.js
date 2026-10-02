/**
 * Client-Side Router
 * Manages Module Mounting/Unmounting and Navigation
 */

import { Store } from './Store.js';
// We will import modules dynamically to avoid circular deps or massive bundle
// For now, we define simple placeholders

export const Router = {
    routes: {
        'dashboard': { label: '案件一覧', icon: 'home', modulePath: '../modules/Project/DashboardView.js' },
        'projects': { label: '案件管理', icon: 'folder', modulePath: '../modules/Project/ProjectListView.js' },
        'canvas': { label: 'デジタル拾い', icon: 'edit', modulePath: '../modules/Canvas/CanvasView.js' },
        'estimation': { label: '積算集計', icon: 'calculator', modulePath: '../modules/Estimation/EstimationView.js' },
        'master-materials': { label: '材料マスタ', icon: 'server', modulePath: '../modules/MasterData/MasterMaterialsView.js' },
    },

    currentModule: null,

    init() {
        console.log("[Router] Initialized");
        this.renderNav();

        // Handle Browser History
        window.addEventListener('popstate', () => this.handleRoute());

        // Default Route
        this.navigate('dashboard');
    },

    /**
     * Navigate to a specific route
     * @param {string} routeKey 
     * @param {Object} params 
     */
    async navigate(routeKey, params = {}) {
        const route = this.routes[routeKey];
        if (!route) {
            console.error(`[Router] Route not found: ${routeKey}`);
            return;
        }

        console.log(`[Router] Navigating to: ${routeKey}`);

        // Update URL
        // history.pushState({}, '', `#${routeKey}`);

        // 1. Unmount Previous
        if (this.currentModule && this.currentModule.unmount) {
            console.log("[Router] Unmounting previous module...");
            this.currentModule.unmount();
        }

        // 2. Clear Container
        const container = document.getElementById('app-root');
        container.innerHTML = '<div class="flex items-center justify-center h-full text-slate-400">Loading module...</div>';

        // 3. UI Updates
        this.updateNavHighlight(routeKey);
        document.getElementById('page-title').textContent = route.label;

        try {
            // 4. Load New Module
            // Note: Dynamic import path relative to this file
            const loadedModule = await import(route.modulePath);

            // 5. Mount
            container.innerHTML = ''; // Clear loader

            if (loadedModule.default && loadedModule.default.mount) {
                this.currentModule = loadedModule.default;
                await this.currentModule.mount(container, params);
            } else {
                container.innerHTML = `<div class="text-red-500">Error: Module ${routeKey} has no default export or mount method.</div>`;
            }

        } catch (error) {
            console.error("[Router] Failed to load module", error);
            container.innerHTML = `<div class="text-red-500">Failed to load module: ${error.message}</div>`;
        }
    },

    renderNav() {
        const menu = document.getElementById('nav-menu');
        if (!menu) return;

        menu.innerHTML = Object.entries(this.routes).map(([key, route]) => `
            <a href="#" data-route="${key}" class="nav-item flex items-center px-4 py-3 text-slate-300 hover:bg-slate-800 transition-colors">
                <span class="mr-3 text-lg opacity-70">●</span> <!-- Icon placeholder -->
                <span class="text-sm font-medium">${route.label}</span>
            </a>
        `).join('');

        // Event Delegation
        menu.addEventListener('click', (e) => {
            const link = e.target.closest('.nav-item');
            if (link) {
                e.preventDefault();
                const route = link.dataset.route;
                this.navigate(route);
            }
        });
    },

    updateNavHighlight(activeRoute) {
        document.querySelectorAll('.nav-item').forEach(el => {
            if (el.dataset.route === activeRoute) {
                el.classList.add('active');
                el.querySelector('span').classList.remove('opacity-70');
                el.querySelector('span').classList.add('text-blue-400');
            } else {
                el.classList.remove('active');
                el.querySelector('span').classList.add('opacity-70');
                el.querySelector('span').classList.remove('text-blue-400');
            }
        });
    },

    handleRoute() {
        // Hash based routing support if needed
    }
};
