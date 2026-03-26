/**
 * UI Manager - Handles global UI components (Toasts, Modals, Loading Overlays)
 * Decoupled from logic modules.
 */

export const UIManager = {
    init() {
        console.log("[UIManager] Initialized");
    },

    /**
     * Show a transient toast message
     * @param {string} message 
     * @param {'info'|'success'|'error'} type 
     */
    showToast(message, type = 'info') {
        const container = document.getElementById('toast-container');
        if (!container) return;

        const toast = document.createElement('div');

        let bgClass = 'bg-slate-800';
        if (type === 'success') bgClass = 'bg-emerald-600';
        if (type === 'error') bgClass = 'bg-rose-600';

        toast.className = `${bgClass} text-white px-4 py-3 rounded shadow-lg min-w-[200px] flex items-center justify-between text-sm transition-all transform translate-y-2 opacity-0`;

        toast.innerHTML = `
            <span>${message}</span>
            <button class="ml-4 text-white/70 hover:text-white">&times;</button>
        `;

        container.appendChild(toast);

        // Animate In
        requestAnimationFrame(() => {
            toast.classList.remove('translate-y-2', 'opacity-0');
        });

        // Auto Dismiss
        setTimeout(() => {
            toast.classList.add('translate-y-2', 'opacity-0');
            setTimeout(() => toast.remove(), 300);
        }, 3000);
    },

    /**
     * Show Loading Indicator
     * @param {boolean} show 
     */
    setLoading(show) {
        // TODO: Implement loading overlay if needed
        const root = document.getElementById('app-root');
        if (show) root.classList.add('opacity-50', 'pointer-events-none');
        else root.classList.remove('opacity-50', 'pointer-events-none');
    }
};
