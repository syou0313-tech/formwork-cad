/**
 * Dashboard View
 */
export default {
    async mount(container, params) {
        console.log("[Dashboard] Mounting...");

        container.innerHTML = `
            <div class="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6 animate-fadeIn">
                <div class="bg-white p-6 rounded-lg shadow-sm border border-slate-200">
                    <h3 class="text-sm font-medium text-slate-500 mb-2">総案件数</h3>
                    <p class="text-3xl font-bold text-slate-800">0</p>
                </div>
                <div class="bg-white p-6 rounded-lg shadow-sm border border-slate-200">
                    <h3 class="text-sm font-medium text-slate-500 mb-2">見積待ち</h3>
                    <p class="text-3xl font-bold text-emerald-600">0</p>
                </div>
                <!-- Add more widgets -->
            </div>
            
            <div class="mt-8 bg-white p-6 rounded-lg shadow-sm border border-slate-200">
                <h3 class="text-lg font-semibold text-slate-800 mb-4">システム稼働状況 (v2 Core)</h3>
                <ul class="list-disc list-inside text-slate-600 space-y-2">
                    <li>コアアーキテクチャ (Store, Router): <span class="text-emerald-500 font-bold">稼働中</span></li>
                    <li>案件管理モジュール: <span class="text-emerald-500 font-bold">稼働中</span></li>
                    <li>図面拾いエンジン: <span class="text-emerald-500 font-bold">稼働中</span></li>
                </ul>
            </div>
        `;
    },

    unmount() {
        console.log("[Dashboard] Unmounting...");
        // Cleanup listeners if any
    }
};
