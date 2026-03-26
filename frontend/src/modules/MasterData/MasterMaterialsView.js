/**
 * Master Materials View
 * CRUD Operations for Materials
 */
import { UIManager } from '../../core/UIManager.js';
import { MasterDataService } from './MasterDataService.js';

const API_BASE = 'http://localhost:8000/api/materials';

export default {
    materials: [],

    async mount(container) {
        console.log("[MasterMaterialsView] Mounting...");
        container.innerHTML = `
            <div class="h-full flex flex-col p-6 overflow-y-auto">
                <header class="mb-6 flex justify-between items-center">
                    <div>
                        <h2 class="text-2xl font-bold text-slate-800">材料マスタ管理</h2>
                        <p class="text-slate-500">積算に使用する材料の単価設定</p>
                    </div>
                    <div class="flex space-x-2">
                         <input type="file" id="inp-import-csv" accept=".csv" class="hidden">
                         <button id="btn-import-csv" class="px-4 py-2 bg-slate-700 text-white rounded hover:bg-slate-800 shadow flex items-center space-x-2">
                            <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-8l-4-4m0 0L8 8m4-4v12"></path></svg>
                            <span>CSVインポート</span>
                        </button>
                        <button id="btn-add-material" class="px-4 py-2 bg-blue-600 text-white rounded hover:bg-blue-700 shadow flex items-center space-x-2">
                            <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 4v16m8-8H4"></path></svg>
                            <span>新規登録</span>
                        </button>
                    </div>
                </header>

                <div class="bg-white rounded-lg shadow border border-slate-200 overflow-hidden">
                    <table class="w-full text-left border-collapse">
                        <thead class="bg-slate-50 text-slate-500 text-xs uppercase font-semibold">
                            <tr>
                                <th class="px-4 py-3 border-b w-16 text-center">ID</th>
                                <th class="px-4 py-3 border-b">Category</th>
                                <th class="px-4 py-3 border-b">Name</th>
                                <th class="px-4 py-3 border-b">Unit</th>
                                <th class="px-4 py-3 border-b text-right">Unit Price</th>
                                <th class="px-4 py-3 border-b text-center w-24">Actions</th>
                            </tr>
                        </thead>
                        <tbody id="materials-tbody" class="text-sm text-slate-700 divide-y divide-slate-100">
                            <!-- Populated via JS -->
                        </tbody>
                    </table>
                </div>
            </div>

            <!-- Edit Modal -->
            <div id="material-modal" class="fixed inset-0 z-50 hidden">
                <div class="absolute inset-0 bg-black/50 backdrop-blur-sm" id="modal-backdrop"></div>
                <div class="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-full max-w-md bg-white rounded-xl shadow-2xl p-6">
                    <h3 id="modal-title" class="text-lg font-bold text-slate-800 mb-4">材料編集</h3>
                    <form id="material-form" class="space-y-4">
                        <input type="hidden" id="inp-id">
                        <div>
                            <label class="block text-xs font-medium text-slate-500 mb-1">名称 (Name)</label>
                            <input type="text" id="inp-name" required class="w-full border rounded px-3 py-2 focus:ring-2 focus:ring-blue-500 outline-none">
                        </div>
                        <div>
                            <label class="block text-xs font-medium text-slate-500 mb-1">カテゴリ (Category)</label>
                            <select id="inp-category" class="w-full border rounded px-3 py-2 outline-none">
                                <option value="wall">壁 (Wall)</option>
                                <option value="column">柱 (Column)</option>
                                <option value="beam">梁 (Beam)</option>
                                <option value="slab">床 (Slab)</option>
                                <option value="general">一般</option>
                            </select>
                        </div>
                        <div class="grid grid-cols-2 gap-4">
                            <div>
                                <label class="block text-xs font-medium text-slate-500 mb-1">単位 (Unit)</label>
                                <input type="text" id="inp-unit" value="㎡" class="w-full border rounded px-3 py-2 outline-none">
                            </div>
                            <div>
                                <label class="block text-xs font-medium text-slate-500 mb-1">単価 (Price)</label>
                                <input type="number" id="inp-price" required min="0" class="w-full border rounded px-3 py-2 outline-none">
                            </div>
                        </div>

                        <div class="flex justify-end space-x-2 pt-4">
                            <button type="button" id="btn-cancel" class="px-4 py-2 text-slate-600 hover:bg-slate-100 rounded">キャンセル</button>
                            <button type="submit" class="px-4 py-2 bg-blue-600 text-white rounded hover:bg-blue-700">保存</button>
                        </div>
                    </form>
                </div>
            </div>
        `;

        this.bindEvents();
        await this.loadMaterials();
    },

    bindEvents() {
        // Modal Controls
        const modal = document.getElementById('material-modal');
        const form = document.getElementById('material-form');

        document.getElementById('btn-add-material').onclick = () => this.openModal();
        document.getElementById('btn-cancel').onclick = () => this.closeModal();
        document.getElementById('modal-backdrop').onclick = () => this.closeModal();

        // CSV Import
        const inpCsv = document.getElementById('inp-import-csv');
        document.getElementById('btn-import-csv').onclick = () => inpCsv.click();

        inpCsv.onchange = async (e) => {
            const file = e.target.files[0];
            if (!file) return;

            if (!file.name.endsWith('.csv')) {
                UIManager.showToast('CSVファイルのみ対応しています', 'error');
                return;
            }

            try {
                UIManager.showToast('インポート中...', 'info');
                const formData = new FormData();
                formData.append('file', file);

                const res = await fetch(`${API_BASE}/import`, { // Note: API_BASE is /api/materials (check backend)
                    method: 'POST',
                    body: formData
                });

                if (!res.ok) {
                    const err = await res.json();
                    throw new Error(err.detail || 'Import failed');
                }

                const result = await res.json();
                UIManager.showToast(result.message || 'インポート完了', 'success');

                // Refresh
                inpCsv.value = ''; // clear
                await this.loadMaterials();
                await MasterDataService.fetchAll();

            } catch (err) {
                console.error(err);
                UIManager.showToast('インポートエラー: ' + err.message, 'error');
            }
        };

        form.onsubmit = async (e) => {
            e.preventDefault();
            await this.saveMaterial();
        };

        // Table Actions Delegation
        document.getElementById('materials-tbody').onclick = (e) => {
            const btnEdit = e.target.closest('.btn-edit');
            const btnDelete = e.target.closest('.btn-delete');

            if (btnEdit) {
                const id = btnEdit.dataset.id;
                const mat = this.materials.find(m => m.id == id);
                if (mat) this.openModal(mat);
            }

            if (btnDelete) {
                const id = btnDelete.dataset.id;
                if (confirm('本当に削除しますか？')) {
                    this.deleteMaterial(id);
                }
            }
        };
    },

    async loadMaterials() {
        try {
            UIManager.showToast('読み込み中...', 'info');
            // Use direct fetch or Service. fetchAll returns combined data, maybe fetchMaterials is better exposed
            const res = await fetch(`${API_BASE}?active_only=true`);
            if (!res.ok) throw new Error("Load failed");
            this.materials = await res.json();
            this.renderTable();
            UIManager.showToast('完了', 'success');
        } catch (e) {
            console.error(e);
            UIManager.showToast('データ取得エラー', 'error');
        }
    },

    renderTable() {
        const tbody = document.getElementById('materials-tbody');
        tbody.innerHTML = this.materials.map(m => `
            <tr class="hover:bg-slate-50 group">
                <td class="px-4 py-3 border-b text-center text-slate-400 font-mono text-xs">${m.id}</td>
                <td class="px-4 py-3 border-b"><span class="px-2 py-1 bg-slate-100 rounded text-xs">${m.category}</span></td>
                <td class="px-4 py-3 border-b font-medium text-slate-700">${m.name}</td>
                <td class="px-4 py-3 border-b text-slate-500">${m.unit}</td>
                <td class="px-4 py-3 border-b text-right font-mono">¥${m.unit_price.toLocaleString()}</td>
                <td class="px-4 py-3 border-b text-center">
                    <div class="flex items-center justify-center space-x-2 opacity-0 group-hover:opacity-100 transition-opacity">
                        <button class="btn-edit p-1 text-blue-600 hover:bg-blue-50 rounded" data-id="${m.id}" title="編集">
                            <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M11 5H6a2 2 0 00-2 2v11a2 2 0 002 2h11a2 2 0 002-2v-5m-1.414-9.414a2 2 0 112.828 2.828L11.828 15H9v-2.828l8.586-8.586z"></path></svg>
                        </button>
                        <button class="btn-delete p-1 text-rose-600 hover:bg-rose-50 rounded" data-id="${m.id}" title="削除">
                            <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16"></path></svg>
                        </button>
                    </div>
                </td>
            </tr>
        `).join('');
    },

    openModal(material = null) {
        const modal = document.getElementById('material-modal');
        const title = document.getElementById('modal-title');

        // Reset Form
        document.getElementById('inp-id').value = '';
        document.getElementById('inp-name').value = '';
        document.getElementById('inp-price').value = '';

        if (material) {
            title.textContent = '材料編集';
            document.getElementById('inp-id').value = material.id;
            document.getElementById('inp-name').value = material.name;
            document.getElementById('inp-category').value = material.category;
            document.getElementById('inp-unit').value = material.unit;
            document.getElementById('inp-price').value = material.unit_price;
        } else {
            title.textContent = '新規材料登録';
        }

        modal.classList.remove('hidden');
    },

    closeModal() {
        document.getElementById('material-modal').classList.add('hidden');
    },

    async saveMaterial() {
        const id = document.getElementById('inp-id').value;
        const payload = {
            name: document.getElementById('inp-name').value,
            category: document.getElementById('inp-category').value,
            unit: document.getElementById('inp-unit').value,
            unit_price: parseInt(document.getElementById('inp-price').value),
            is_active: true
        };

        try {
            UIManager.showToast('保存中...', 'info');
            const method = id ? 'PUT' : 'POST';
            const url = id ? `${API_BASE}/${id}` : API_BASE;

            const res = await fetch(url, {
                method: method,
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(payload)
            });

            if (!res.ok) throw new Error("Save failed");

            this.closeModal();
            UIManager.showToast('保存しました', 'success');

            // Reload List & Update Cache
            await this.loadMaterials();
            await MasterDataService.fetchAll(); // Background Sync

        } catch (e) {
            console.error(e);
            UIManager.showToast('保存エラー: ' + e.message, 'error');
        }
    },

    async deleteMaterial(id) {
        try {
            const res = await fetch(`${API_BASE}/${id}`, { method: 'DELETE' });
            if (!res.ok) throw new Error("Delete failed");

            UIManager.showToast('削除しました', 'success');
            await this.loadMaterials();
            await MasterDataService.fetchAll(); // Background Sync

        } catch (e) {
            console.error(e);
            UIManager.showToast('削除エラー', 'error');
        }
    }
};
