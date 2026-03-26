/**
 * Formwork Estimation System v2 - Core Application Entry
 */

import { Router } from './Router.js';
import { Store } from './Store.js';
import { UIManager } from './UIManager.js';
import { MasterDataService } from '../modules/MasterData/MasterDataService.js';

export class App {
    static async init() {
        console.log("[Core] App Initializing...");

        // 1. Initialize State Store
        Store.init();

        // 2. Initialize UI Manager (Toasts, Modals)
        UIManager.init();

        // 3. Start Loading Master Data (Async)
        MasterDataService.fetchAll().then(success => {
            if (success) {
                console.log("[Core] Master Data synced.");
            } else {
                UIManager.showToast('マスタデータの取得に失敗しました', 'warning');
            }
        });

        // 4. Initialize Router (and Load Routes)
        Router.init();

        // 4. Bind Global Errors
        window.addEventListener('error', (e) => {
            console.error("[Global Error]", e.error);
            UIManager.showToast(`System Error: ${e.message}`, 'error');
        });

        console.log("[Core] App Ready.");
    }
}

// Boot
document.addEventListener('DOMContentLoaded', () => {
    App.init();
});
