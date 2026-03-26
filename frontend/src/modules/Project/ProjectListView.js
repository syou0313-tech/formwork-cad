/**
 * Project List View
 */
import { ProjectService } from './ProjectService.js';
import { UIManager } from '../../core/UIManager.js';
import { Router } from '../../core/Router.js';
import { Store } from '../../core/Store.js';

export default {
    async mount(container) {
        console.log("[ProjectList] Mounting...");
        this.container = container;

        // Initial Render (Skeleton/Loading)
        this.renderLayout();
        this.renderLoading();

        // Fetch Data
        try {
            this.projects = await ProjectService.getAll();
            console.log("[ProjectList] Projects Loaded:", this.projects); // LOG
            this.renderTable(this.projects);
        } catch (e) {
            this.renderError(e.message);
        }
    },

    renderLayout() {
        this.container.innerHTML = `
            <div class="space-y-6 animate-fadeIn">
                <!-- Header / Actions -->
                <div class="flex justify-between items-center bg-white p-4 rounded-lg shadow-sm border border-slate-200">
                    <div>
                        <h2 class="text-xl font-bold text-slate-800">案件管理</h2>
                        <p class="text-sm text-slate-500">施工案件の一覧管理と新規作成を行います。</p>
                    </div>
                    <button id="btn-new-project" class="bg-blue-600 hover:bg-blue-700 text-white px-5 py-2.5 rounded-lg shadow-md transition-all flex items-center font-medium">
                        <svg class="w-5 h-5 mr-2" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 4v16m8-8H4"></path></svg>
                        新規案件作成
                    </button>
                </div>

                <!-- Table Content -->
                <div id="project-table-container" class="bg-white rounded-lg shadow-sm border border-slate-200 overflow-hidden min-h-[400px]">
                    <!-- Table injected here -->
                </div>
            </div>
            
            <!-- Modal Portal Target (reused globally or locally) -->
        `;

        // Bind New Project Button
        document.getElementById('btn-new-project').addEventListener('click', () => this.openProjectModal());
    },

    renderLoading() {
        const el = document.getElementById('project-table-container');
        if (el) {
            el.innerHTML = `
                <div class="flex flex-col items-center justify-center h-64 text-slate-400">
                    <svg class="animate-spin h-8 w-8 mb-4 text-blue-500" xmlns="http://www.w3.org/2000/svg" fill="none" viewBox="0 0 24 24">
                        <circle class="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" stroke-width="4"></circle>
                        <path class="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z"></path>
                    </svg>
                    <span>案件データを読み込み中...</span>
                </div>
            `;
        }
    },

    renderError(msg) {
        const el = document.getElementById('project-table-container');
        if (el) {
            el.innerHTML = `
                <div class="flex flex-col items-center justify-center h-64 text-rose-500">
                    <p class="font-bold mb-2">案件データの読み込みに失敗しました</p>
                    <p class="text-sm text-black">${msg}</p>
                    <button class="mt-4 text-blue-600 hover:underline" onclick="this.closest('.space-y-6').remove(); window.location.reload()">再試行</button>
                </div>
            `;
        }
    },

    renderTable(projects) {
        const el = document.getElementById('project-table-container');
        if (!el) return;

        if (projects.length === 0) {
            el.innerHTML = `
                <div class="flex flex-col items-center justify-center h-64 text-slate-400">
                    <div class="bg-slate-50 p-6 rounded-full mb-4">
                        <svg class="w-8 h-8" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M20 13V6a2 2 0 00-2-2H6a2 2 0 00-2 2v7m16 0v5a2 2 0 01-2 2H6a2 2 0 01-2-2v-5m16 0h-2.586a1 1 0 00-.707.293l-2.414 2.414a1 1 0 01-.707.293h-3.172a1 1 0 01-.707-.293l-2.414-2.414A1 1 0 006.586 13H4"></path></svg>
                    </div>
                    <p class="text-lg font-medium text-slate-600">案件が見つかりません</p>
                    <p class="text-sm text-slate-400">新しい案件を作成して作業を開始してください。</p>
                </div>
            `;
            return;
        }

        const rows = projects.map(p => `
            <tr class="hover:bg-slate-50 border-b border-slate-100 last:border-0 transition-colors group cursor-pointer" data-id="${p.id}">
                <td class="px-6 py-4">
                    <div class="font-semibold text-slate-800">${p.name || 'Untitled'}</div>
                    <div class="text-xs text-slate-400">${p.id}</div>
                </td>
                <td class="px-6 py-4 max-w-xs truncate text-slate-600" title="${p.description || ''}">
                    ${p.description || '-'}
                </td>
                <td class="px-6 py-4">
                    <span class="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium bg-blue-100 text-blue-800">
                        ${p.status || 'Active'}
                    </span>
                </td>
                <td class="px-6 py-4 text-xs text-slate-500">
                    ${p.created_at ? new Date(p.created_at).toLocaleDateString() : '-'}
                </td>
                <td class="px-6 py-4 text-right">
                    <div class="invisible group-hover:visible flex justify-end space-x-2">
                        <button class="btn-edit text-slate-400 hover:text-blue-600 transition-colors p-1" data-id="${p.id}" title="Edit">
                            <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M11 5H6a2 2 0 00-2 2v11a2 2 0 002 2h11a2 2 0 002-2v-5m-1.414-9.414a2 2 0 112.828 2.828L11.828 15H9v-2.828l8.586-8.586z"></path></svg>
                        </button>
                        <button class="btn-delete text-slate-400 hover:text-rose-600 transition-colors p-1" data-id="${p.id}" title="Delete">
                            <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16"></path></svg>
                        </button>
                    </div>
                </td>
            </tr>
        `).join('');

        el.innerHTML = `
            <table class="w-full text-left border-collapse">
                <thead>
                    <tr class="bg-slate-50 text-slate-500 text-xs uppercase tracking-wider border-b border-slate-200">
                        <th class="px-6 py-3 font-semibold">案件名</th>
                        <th class="px-6 py-3 font-semibold">概要</th>
                        <th class="px-6 py-3 font-semibold">ステータス</th>
                        <th class="px-6 py-3 font-semibold">作成日</th>
                        <th class="px-6 py-3 font-semibold text-right">操作</th>
                    </tr>
                </thead>
                <tbody class="text-sm">
                    ${rows}
                </tbody>
            </table>
        `;

        // Bind Row Actions
        el.querySelectorAll('tbody tr').forEach(tr => {
            tr.onclick = (e) => {
                // Ignore if clicked on action buttons
                if (e.target.closest('button')) return;

                const id = tr.dataset.id;
                console.log("[ProjectList] Row clicked. ID:", id); // LOG
                this.openProject(id);
            };
        });

        el.querySelectorAll('.btn-delete').forEach(btn => {
            btn.onclick = (e) => this.handleDelete(e, btn.dataset.id);
        });

        el.querySelectorAll('.btn-edit').forEach(btn => {
            // Placeholder: Implement edit later if needed, or re-use create modal
            btn.onclick = () => UIManager.showToast('Edit feature coming in next step', 'info');
        });
    },

    async handleDelete(e, id) {
        if (!confirm('本当にこの案件を削除しますか？')) return;

        // Visual Feedback immediate
        const row = e.target.closest('tr');
        row.style.opacity = '0.5';

        try {
            await ProjectService.delete(id);
            UIManager.showToast('案件を削除しました', 'success');
            // Remove row properly
            row.remove();

            // If empty, re-render
            const tbody = document.querySelector('tbody');
            if (tbody && tbody.children.length === 0) {
                this.renderTable([]);
            }

        } catch (error) {
            row.style.opacity = '1'; // Revert
            // Error handling done by API service
        }
    },

    async openProject(id) {
        console.log("[ProjectList] openProject called with:", id);
        if (!id) return;

        const project = this.projects.find(p => String(p.id) === String(id));
        console.log("[ProjectList] Found project:", project);

        if (project) {
            // Use static Store
            console.log("[ProjectList] Updating Store and Navigating...");
            Store.update(s => ({ currentProject: project }));
            Router.navigate('canvas', { projectId: id });
        } else {
            console.error("[ProjectList] Project not found in local cache!");
        }
    },

    openProjectModal() {
        // We will inject the modal HTML dynamically into the #modal-root
        const modalRoot = document.getElementById('modal-root');
        const modalContent = document.getElementById('modal-content');

        modalContent.innerHTML = `
            <div class="flex justify-between items-center mb-6">
                <h3 class="text-xl font-bold text-slate-800">新規案件の作成</h3>
                <button id="modal-close" class="text-slate-400 hover:text-slate-600 text-2xl">&times;</button>
            </div>
            
            <form id="create-project-form" class="space-y-4">
                <div>
                    <label class="block text-sm font-medium text-slate-700 mb-1">案件名</label>
                    <input type="text" name="title" required class="w-full px-4 py-2 border border-slate-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500 outline-none transition-all" placeholder="例: ○○ビル建設工事">
                </div>
                <div>
                    <label class="block text-sm font-medium text-slate-700 mb-1">概要</label>
                    <textarea name="description" rows="3" class="w-full px-4 py-2 border border-slate-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500 outline-none transition-all" placeholder="工事の詳細やメモ..."></textarea>
                </div>
                
                <div class="flex justify-end space-x-3 mt-6 pt-4 border-t border-slate-100">
                    <button type="button" id="modal-cancel" class="px-5 py-2 text-slate-600 hover:bg-slate-100 rounded-lg transition-colors font-medium">キャンセル</button>
                    <button type="submit" class="px-5 py-2 bg-blue-600 hover:bg-blue-700 text-white rounded-lg shadow transition-colors font-medium">作成する</button>
                </div>
            </form>
        `;

        // Show Modal
        modalRoot.classList.remove('hidden');

        // Handlers
        const close = () => modalRoot.classList.add('hidden');
        document.getElementById('modal-close').onclick = close;
        document.getElementById('modal-cancel').onclick = close;
        document.getElementById('modal-backdrop').onclick = close;

        document.getElementById('create-project-form').onsubmit = async (e) => {
            e.preventDefault();
            const formData = new FormData(e.target);
            const data = {
                name: formData.get('title'),
                description: formData.get('description')
                // status field does not exist in backend schema yet
            };

            try {
                // Show loading state on button
                const submitBtn = e.target.querySelector('button[type="submit"]');
                const originalText = submitBtn.textContent;
                submitBtn.disabled = true;
                submitBtn.textContent = '作成中...';

                await ProjectService.create(data);

                UIManager.showToast('案件を作成しました', 'success');
                close();

                // Refresh List
                this.mount(this.container);

            } catch (error) {
                // Error toast handled by API
                const submitBtn = e.target.querySelector('button[type="submit"]');
                submitBtn.disabled = false;
                submitBtn.textContent = '作成する';
            }
        };
    },

    unmount() {
        console.log("[ProjectList] Unmounted");
        // Cleanup logic if needed
    }
};
