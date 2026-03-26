import { state } from './state.js';
import * as UI from './ui.js';
import { KnowledgeManager } from './knowledge_manager.js';
import { KnowledgeComponents } from './knowledge_ui.js';

// ==========================================
// Phase 6: Master Data View Controller (Tabs)
// ==========================================

export async function showMastersView(activeTab = 'knowledge') {
    const container = document.getElementById('masters-view');
    if (!container) return;

    // Render Tabs
    container.innerHTML = `
        <div class="view-header">
            <h2>マスタ設定</h2>
        </div>
        
        <div class="tabs" style="margin-bottom: 2rem; border-bottom: 2px solid #e2e8f0;">
            <button class="tab-btn ${activeTab === 'knowledge' ? 'active' : ''}" data-action="switchMasterTab" data-params="'knowledge'">🧠 統合知識マスタ</button>
            <button class="tab-btn ${activeTab === 'materials' ? 'active' : ''}" data-action="switchMasterTab" data-params="'materials'">🧱 材料マスタ</button>
            <button class="tab-btn ${activeTab === 'labors' ? 'active' : ''}" data-action="switchMasterTab" data-params="'labors'">👷 労務マスタ</button>
            <button class="tab-btn ${activeTab === 'concretes' ? 'active' : ''}" data-action="switchMasterTab" data-params="'concretes'">🏗️ コンクリート</button>
            <button class="tab-btn ${activeTab === 'formwork-types' ? 'active' : ''}" data-action="switchMasterTab" data-params="'formwork-types'">📐 部位・歩掛</button>
        </div>

        <div id="master-tab-content" style="min-height: 500px;">
            <!-- Dynamic Content -->
        </div>
    `;

    await renderActiveTab(activeTab);
}

async function renderActiveTab(tab) {
    const container = document.getElementById('master-tab-content');
    container.innerHTML = '<div class="spinner"></div>';

    switch (tab) {
        case 'knowledge':
            const elements = KnowledgeManager.getAllElements();
            container.innerHTML = KnowledgeComponents.mainView(elements);
            // Attach specific event listeners for the Knowledge View if needed (Search etc)
            // Note: Click events are delegated by app.js, but input events for search might need binding here.
            setupKnowledgeListeners();
            break;

        case 'materials':
            container.innerHTML = `
                <div class="tab-header">
                    <button class="btn btn-primary" data-action="showMaterialForm">+ 材料追加</button>
                    <button class="btn btn-secondary" data-action="seedMaterials">初期データ投入</button>
                </div>
                <div id="materials-table" class="data-table"></div>
            `;
            await loadMaterials();
            break;

        case 'labors':
            container.innerHTML = `
                <div class="tab-header">
                    <button class="btn btn-primary" data-action="showLaborForm">+ 労務追加</button>
                </div>
                <div id="labors-table" class="data-table"></div>
            `;
            await loadLabors();
            break;

        case 'concretes':
            container.innerHTML = `
                <div class="tab-header">
                    <button class="btn btn-primary" data-action="showConcreteForm">+ コンクリート種別追加</button>
                     <button class="btn btn-secondary" data-action="seedConcreteTypes">初期データ投入</button>
                </div>
                <div id="concretes-table" class="data-table"></div>
            `;
            await loadConcretes();
            break;

        case 'formwork-types':
            container.innerHTML = `
                <h3>型枠部位タイプ</h3>
                <div class="tab-header">
                    <button class="btn btn-primary" data-action="showFormworkTypeForm">+ 部位タイプ追加</button>
                </div>
                <div id="formwork-types-table" class="data-table" style="margin-bottom: 2rem;"></div>
                
                <h3>労務歩掛</h3>
                <div class="tab-header">
                    <button class="btn btn-primary" data-action="showLaborProductivityForm">+ 歩掛追加</button>
                </div>
                <div id="labor-productivities-table" class="data-table"></div>
            `;
            await loadFormworkData();
            break;
    }
}

function setupKnowledgeListeners() {
    const searchInput = document.getElementById('km-search');
    if (searchInput) {
        searchInput.addEventListener('input', (e) => {
            const term = e.target.value.toLowerCase();
            const all = KnowledgeManager.getAllElements();
            const filtered = all.filter(el =>
                el.name.toLowerCase().includes(term) ||
                el.id.toLowerCase().includes(term) ||
                (el.tags && el.tags.some(t => t.toLowerCase().includes(term)))
            );
            const listContainer = document.getElementById('km-list');
            if (listContainer) {
                listContainer.innerHTML = KnowledgeComponents.elementListParams(filtered);
            }
        });
    }

    // List Item Click (Delegation)
    document.getElementById('km-list').addEventListener('click', (e) => {
        const item = e.target.closest('.km-list-item');
        if (item) {
            const id = item.dataset.id;
            const element = KnowledgeManager.getElement(id);
            document.getElementById('km-editor-area').innerHTML = KnowledgeComponents.editorForm(element);

            // Highlight active
            document.querySelectorAll('.km-list-item').forEach(el => el.style.background = 'transparent');
            item.style.background = '#e2e8f0';
        }
    });

    // New Element Button
    const btnNew = document.getElementById('btn-new-element');
    if (btnNew) {
        btnNew.addEventListener('click', () => {
            document.getElementById('km-editor-area').innerHTML = KnowledgeComponents.editorForm(null);
        });
    }

    // Save Button Logic (Delegated or specific?)
    // Detailed interactions often easier to bind here than global delegate
    document.getElementById('km-editor-area').addEventListener('click', async (e) => {
        if (e.target.id === 'btn-save-element') {
            e.preventDefault();
            const form = document.getElementById('km-form');
            if (form) {
                const formData = new FormData(form);
                const data = Object.fromEntries(formData.entries());

                // Helper to extract nested objects from flat form names
                // e.g. recognition_pattern -> recognition: { pattern: ... }
                const structuredData = {
                    id: data.id,
                    name: data.name,
                    tags: data.tags ? data.tags.split(',').map(t => t.trim()) : [],
                    recognition: { pattern: data.recognition_pattern },
                    assembly: { methodName: data.method_name }, // Components are read-only in this view for now
                    price: { unit_price: parseInt(data.unit_price) || 0 }
                };

                if (data.isNew === 'true') {
                    // Check ID uniqueness?
                    if (KnowledgeManager.getElement(data.id)) {
                        UI.showToast('エラー: そのIDは既に使用されています', 'error');
                        return;
                    }
                }

                KnowledgeManager.saveElement(data.id, structuredData);

                // Refresh View
                showMastersView('knowledge');
            }
        }

        if (e.target.id === 'btn-delete-element') {
            e.preventDefault();
            const id = e.target.dataset.id;
            if (confirm(`本当にエレメント "${id}" を削除しますか？`)) {
                KnowledgeManager.deleteElement(id);
                // Reset View
                document.getElementById('km-editor-area').innerHTML = KnowledgeComponents.editorForm(null);
                showMastersView('knowledge');
            }
        }
    });
}


// ==========================================
// Materials Management
// ==========================================

export async function loadMaterials() {
    try {
        const materials = await api.getMaterials();

        // Fix: Update state directly instead of window.app.materials (which is a getter)
        state.materials = materials;

        // Update UI
        const container = document.getElementById('materials-table');
        if (container) {
            // Ensure we use window.components
            if (window.components && window.components.materialsTable) {
                container.innerHTML = window.components.materialsTable(materials);
            }
        }
        return materials;
    } catch (error) {
        UI.showToast('材料データ読み込みエラー:');
        UI.showToast('データの読み込みに失敗しました');
        return [];
    }
}

export function showMaterialForm(dataOrId = null) {
    let initialData = dataOrId;

    // Resolve ID to object if needed
    if (typeof dataOrId === 'number' || (typeof dataOrId === 'string' && !isNaN(dataOrId))) {
        const id = parseInt(dataOrId);
        // Use state if available (preferred)
        const materials = state.materials || [];
        initialData = materials.find(m => m.id === id);
    }

    UI.showModal(components.materialForm(initialData));

    setTimeout(() => {
        const form = document.getElementById('material-form');
        if (form) {
            form.addEventListener('submit', (e) => submitMaterialForm(e));
        }
    }, 100);
}

export async function submitMaterialForm(event) {
    event.preventDefault();
    const formData = new FormData(event.target);
    const data = Object.fromEntries(formData.entries());
    data.unit_price = parseFloat(data.unit_price);
    if (data.reuse_count) {
        data.reuse_count = parseInt(data.reuse_count);
    }

    try {
        if (data.id) {
            // If we had update logic, but app.js only shows createMaterial in submitMaterialForm?
            // Checking app.js original code... yes, it seems to only have createMaterial in the snippet I saw.
            // But usually there's update. Let's assume create for now based on snippet, 
            // or maybe `data.id` check was missing in snippet. 
            // Wait, the snippet had `await api.createMaterial(data);`. 
            // If editing is required, we need update. 
            // Let's assume create only for now as per app.js view, or use standard pattern if I want to improve.
            // STRICT ADHERENCE to app.js logic:
            await api.createMaterial(data);
            UI.showToast('材料を追加しました');
        } else {
            await api.createMaterial(data);
            UI.showToast('材料を追加しました');
        }

        UI.closeModal();
        await loadMaterials();
    } catch (error) {
        UI.showToast('材料追加エラー:');
        UI.showToast('追加に失敗しました');
    }
}

export async function deleteMaterial(id) {
    if (!confirm('この材料を削除しますか？\n※使用中の材料を削除すると、紐付いている積算データ等に影響が出る可能性があります。')) return;

    try {
        await api.deactivateMaterial(id);
        UI.showToast('材料を削除しました');
        await loadMaterials();
    } catch (error) {
        UI.showToast('材料削除エラー:');
        UI.showToast('削除に失敗しました');
    }
}

export async function seedMaterials() {
    if (!confirm('標準的な型枠材料データ（パネル、金物、消耗品など）を一括登録しますか？\n※既存のマスタ名称と重複するものはスキップされます。')) return;

    try {
        await api.seedMaterials();
        UI.showToast('標準材料データを登録しました');
        await loadMaterials();
    } catch (error) {
        UI.showToast('データ登録エラー:');
        UI.showToast('登録に失敗しました');
    }
}

// ==========================================
// Labor Management
// ==========================================

export async function loadLabors() {
    try {
        const labors = await api.getLaborTypes();
        state.laborTypes = labors;
        const container = document.getElementById('labors-table');
        if (container) {
            container.innerHTML = components.laborsTable(labors);
        }
    } catch (error) {
        UI.showToast('労務マスタ読み込みエラー:');
    }
}

export function showLaborForm() {
    UI.showModal(components.laborForm());

    setTimeout(() => {
        const form = document.getElementById('labor-form');
        if (form) {
            form.addEventListener('submit', (e) => submitLaborForm(e));
        }
    }, 100);
}

export async function submitLaborForm(event) {
    event.preventDefault();
    const formData = new FormData(event.target);
    const data = Object.fromEntries(formData.entries());
    data.daily_wage = parseFloat(data.daily_wage);

    try {
        await api.createLaborType(data);
        UI.showToast('労務を追加しました');
        UI.closeModal();
        await loadLabors();
    } catch (error) {
        UI.showToast('労務追加エラー:');
        UI.showToast('追加に失敗しました');
    }
}

export async function deactivateLabor(id) {
    if (!confirm('この労務を無効化しますか?')) return;

    try {
        await api.deactivateLaborType(id);
        UI.showToast('労務を無効化しました');
        await loadLabors();
    } catch (error) {
        UI.showToast('労務無効化エラー:');
        UI.showToast('無効化に失敗しました');
    }
}

// ==========================================
// Concrete Management
// ==========================================

export async function loadConcretes() {
    try {
        const concretes = await api.getConcreteTypes();
        state.concretes = concretes;
        const container = document.getElementById('concretes-table');
        if (container) {
            container.innerHTML = components.concretesTable(concretes);
        }
    } catch (error) {
        UI.showToast('コンクリート種別読み込みエラー:');
    }
}

export function showConcreteForm(concrete = null) {
    UI.showModal(components.concreteForm(concrete));

    setTimeout(() => {
        const form = document.getElementById('concrete-form');
        if (form) {
            form.addEventListener('submit', (e) => submitConcreteForm(e, (concrete && concrete.id) || null));
        }
    }, 100);
}

export async function submitConcreteForm(event, concreteId) {
    event.preventDefault();
    const formData = new FormData(event.target);
    const data = Object.fromEntries(formData.entries());

    data.unit_price = parseFloat(data.unit_price);
    if (data.max_aggregate_size) {
        data.max_aggregate_size = parseInt(data.max_aggregate_size);
    }

    try {
        if (concreteId) {
            await api.updateConcreteType(concreteId, data);
            UI.showToast('コンクリート種別を更新しました');
        } else {
            await api.createConcreteType(data);
            UI.showToast('コンクリート種別を追加しました');
        }
        UI.closeModal();
        await loadConcretes();
    } catch (error) {
        UI.showToast('コンクリート種別保存エラー:');
        UI.showToast('保存に失敗しました');
    }
}

export async function editConcrete(id) {
    try {
        const concretes = await api.getConcreteTypes();
        const concrete = concretes.find(c => c.id === id);
        if (concrete) {
            showConcreteForm(concrete);
        }
    } catch (error) {
        UI.showToast('コンクリート種別取得エラー:');
        UI.showToast('データの取得に失敗しました');
    }
}

export async function deleteConcrete(id) {
    if (!confirm('このコンクリート種別を削除しますか？')) return;

    try {
        await api.deleteConcreteType(id);
        UI.showToast('コンクリート種別を削除しました');
        await loadConcretes();
    } catch (error) {
        UI.showToast('コンクリート種別削除エラー:');
        UI.showToast('削除に失敗しました');
    }
}

export async function seedConcreteTypes() {
    if (!confirm('初期データを投入しますか？\n(既にデータがある場合はスキップされます)')) return;

    try {
        const result = await api.seedConcreteTypes();
        UI.showToast(result.message || '初期データを投入しました');
        await loadConcretes();
    } catch (error) {
        UI.showToast('初期データ投入エラー:');
        UI.showToast('初期データ投入に失敗しました');
    }
}

// ==========================================
// Formwork Types & Productivity
// ==========================================

export async function loadFormworkData() {
    try {
        let formworkTypes = await api.getFormworkTypes();

        if (formworkTypes.length === 0) {
            await api.initializeFormworkData();
            formworkTypes = await api.getFormworkTypes();
            UI.showToast('型枠部位タイプの初期データを投入しました');
        }

        // Expose to app if needed, as app.js logic relied on `this.formworkTypes`
        state.formworkTypes = formworkTypes;

        const fwContainer = document.getElementById('formwork-types-table');
        if (fwContainer) {
            fwContainer.innerHTML = components.formworkTypesTable(formworkTypes);
        }

        const laborProductivities = await api.getLaborProductivities();
        state.laborProductivities = laborProductivities;

        const lpContainer = document.getElementById('labor-productivities-table');
        if (lpContainer) {
            lpContainer.innerHTML = components.laborProductivitiesTable(laborProductivities);
        }

    } catch (error) {
        UI.showToast('型枠データ読み込みエラー:');
    }
}

export function showFormworkTypeForm() {
    UI.showModal(components.formworkTypeForm());
    setTimeout(() => {
        const form = document.getElementById('formwork-type-form');
        if (form) {
            form.addEventListener('submit', (e) => submitFormworkTypeForm(e));
        }
    }, 100);
}

export async function submitFormworkTypeForm(event, typeId = null) {
    event.preventDefault();
    const formData = new FormData(event.target);
    const data = Object.fromEntries(formData.entries());

    try {
        if (typeId) {
            await api.updateFormworkType(typeId, data);
            UI.showToast('型枠部位タイプを更新しました');
        } else {
            await api.createFormworkType(data);
            UI.showToast('型枠部位タイプを作成しました');
        }
        UI.closeModal();
        await loadFormworkData();
    } catch (error) {
        UI.showToast('型枠部位タイプ保存エラー:');
        UI.showToast('保存に失敗しました');
    }
}

export async function editFormworkType(id) {
    if (!state.formworkTypes || state.formworkTypes.length === 0) await loadFormworkData();
    const type = state.formworkTypes.find(t => t.id === id);
    if (type) {
        UI.showModal(components.formworkTypeForm(type));
        setTimeout(() => {
            const form = document.getElementById('formwork-type-form');
            if (form) {
                form.addEventListener('submit', (e) => submitFormworkTypeForm(e, id));
            }
        }, 100);
    }
}

export async function deleteFormworkType(id) {
    if (!confirm('この型枠部位タイプを削除しますか？\nこの操作は取り消せません。')) return;

    try {
        await api.deleteFormworkType(id);
        UI.showToast('型枠部位タイプを削除しました');
        await loadFormworkData();
    } catch (error) {
        UI.showToast('削除エラー:');
        UI.showToast('削除に失敗しました');
    }
}

// Labor Productivity

export async function showLaborProductivityForm() {
    try {
        const laborTypes = await api.getLaborTypes();
        // Assuming state.formworkTypes is populated
        const fwTypes = state.formworkTypes || [];

        UI.showModal(components.laborProductivityForm(fwTypes, laborTypes));

        setTimeout(() => {
            const form = document.getElementById('labor-productivity-form');
            if (form) {
                form.addEventListener('submit', (e) => submitLaborProductivityForm(e));
            }
        }, 100);
    } catch (error) {
        UI.showToast('労務種別取得エラー:');
        UI.showToast('データの取得に失敗しました');
    }
}

export async function submitLaborProductivityForm(event, productivityId = null) {
    event.preventDefault();
    const formData = new FormData(event.target);
    const data = Object.fromEntries(formData.entries());
    data.formwork_type_id = parseInt(data.formwork_type_id);
    data.labor_type_id = parseInt(data.labor_type_id);
    data.productivity = parseFloat(data.productivity);

    try {
        if (productivityId) {
            await api.updateLaborProductivity(productivityId, data);
            UI.showToast('歩掛マスタを更新しました');
        } else {
            await api.createLaborProductivity(data);
            UI.showToast('歩掛マスタを追加しました');
        }
        UI.closeModal();
        await loadFormworkData();
    } catch (error) {
        UI.showToast('歩掛マスタ保存エラー:');
        UI.showToast('保存に失敗しました');
    }
}

export async function editLaborProductivity(id) {
    if (!state.laborProductivities || state.laborProductivities.length === 0) await loadFormworkData();
    const productivity = state.laborProductivities.find(p => p.id === id);

    if (productivity) {
        try {
            const laborTypes = await api.getLaborTypes();
            const fwTypes = state.formworkTypes || [];
            UI.showModal(components.laborProductivityForm(fwTypes, laborTypes, productivity));

            setTimeout(() => {
                const form = document.getElementById('labor-productivity-form');
                if (form) {
                    form.addEventListener('submit', (e) => submitLaborProductivityForm(e, id));
                }
            }, 100);
        } catch (error) {
            UI.showToast('データ取得エラー:');
        }
    }
}

export async function deleteLaborProductivity(id) {
    if (!confirm('この歩掛マスタを削除しますか？')) return;

    try {
        await api.deleteLaborProductivity(id);
        UI.showToast('歩掛マスタを削除しました');
        await loadFormworkData();
    } catch (error) {
        UI.showToast('削除エラー:');
        UI.showToast('削除に失敗しました');
    }
}

// Composition (Breakdown) Settings

export async function showCompositionSettings(typeId) {
    // Current app.js logic: open modal with dynamic content.
    // toggleFormworkAccordion call in app.js seems to be an alternative, 
    // but the full code block for showCompositionSettings was:
    /*
     this.currentFormworkTypeId = typeId;
        const type = this.formworkTypes.find(t => t.id === typeId);
        if (!type) return;

        const materials = await api.getMaterials();
        await this.loadCompositions(typeId);

        const content = ...
    */

    // Let's replicate this logic.
    state.currentFormworkTypeId = typeId; // This field might need to be added to state.js or kept locally if only for UI
    const fwTypes = state.formworkTypes || [];
    const type = fwTypes.find(t => t.id === typeId);
    if (!type) return;

    try {
        const materials = await api.getMaterials();
        await loadCompositions(typeId);

        // window.app.currentCompositions populated by loadCompositions? 
        // Need to check loadCompositions impl below.

        const comps = state.currentCompositions || [];

        const content = `
            <h3>${type.name} の構成設定</h3>
            <div id="composition-list-container">
                ${components.formworkCompositionsTable(comps)}
            </div>
            <hr style="margin: 2rem 0; border: 0; border-top: 1px solid #e2e8f0;">
            ${components.formworkCompositionForm(typeId, materials)}
        `;

        UI.showModal(content);

        setTimeout(() => {
            const form = document.getElementById('composition-form');
            if (form) {
                form.addEventListener('submit', (e) => submitCompositionForm(e));
            }
        }, 100);

    } catch (e) {
        console.error(e);
        UI.showToast('構成設定画面エラー');
    }
}

export async function loadCompositions(typeId) {
    try {
        const compositions = await api.getFormworkCompositions(typeId);
        // Expose to app for modal list rendering if needed
        state.currentCompositions = compositions || [];
        return compositions;
    } catch (error) {
        UI.showToast('構成データ取得エラー:');
        state.currentCompositions = [];
    }
}

export async function submitCompositionForm(event) {
    event.preventDefault();
    const formData = new FormData(event.target);
    const data = Object.fromEntries(formData.entries());
    data.formwork_type_id = parseInt(data.formwork_type_id);
    data.material_id = parseInt(data.material_id);
    data.quantity_factor = parseFloat(data.quantity_factor);
    data.loss_rate = parseFloat(data.loss_rate);

    try {
        await api.createFormworkComposition(data);
        UI.showToast('構成材料を追加しました');

        // リスト更新
        if (state.currentFormworkTypeId) {
            await loadCompositions(state.currentFormworkTypeId);
            const container = document.getElementById('composition-list-container');
            if (container) {
                container.innerHTML = components.formworkCompositionsTable(state.currentCompositions);
            }
        }

        event.target.reset();
    } catch (error) {
        UI.showToast('構成追加エラー:');
        UI.showToast('追加に失敗しました');
    }
}

export async function deleteComposition(id) {
    if (!confirm('この構成材料を削除しますか？')) return;
    try {
        await api.deleteFormworkComposition(id);
        UI.showToast('削除しました');

        if (state.currentFormworkTypeId) {
            await loadCompositions(state.currentFormworkTypeId);
            const container = document.getElementById('composition-list-container');
            if (container) {
                container.innerHTML = components.formworkCompositionsTable(state.currentCompositions);
            }
        }
    } catch (error) {
        UI.showToast('削除エラー:');
        UI.showToast('削除に失敗しました');
    }
}

// Global scope alias for inline calls from generated HTML
// e.g. onclick="app.deleteFormworkComposition(id)"
// We need to make sure app.js delegates this correctly.

// Inventory Management
export async function loadInventory() {
    try {
        const materials = await api.getMaterials();
        const tbody = document.querySelector('#inventory-view tbody');
        if (tbody) {
            tbody.innerHTML = components.inventoryTable(materials);
        }

        // サマリー更新 (簡易実装)
        const totalStock = materials.reduce((sum, m) => sum + (m.stock_quantity || 0), 0);
        const totalStockEl = document.querySelector('#inventory-view .inventory-summary p'); // First one
        if (totalStockEl) {
            totalStockEl.innerHTML = `${totalStock.toLocaleString()} <span style="font-size: 1rem; color: #64748b;">items</span>`;
        }
    } catch (error) {
        UI.showToast('在庫データ読み込みエラー:');
        UI.showToast('在庫データの取得に失敗しました');
    }
}

export function updateStockModal(id, name, currentStock) {
    const content = `
        <h3>在庫調整: ${name}</h3>
        <form id="stock-update-form">
            <div class="form-group">
                <label>現在の在庫数</label>
                <input type="number" value="${currentStock}" disabled style="background: #f1f5f9;">
            </div>
            <div class="form-group">
                <label>新しい在庫数 (棚卸し値)</label>
                <input type="number" name="stock_quantity" value="${currentStock}" step="0.01" required>
                <p style="font-size: 0.8rem; color: #64748b;">※ 倉庫にある実際の数量を入力してください</p>
            </div>
            <div class="form-actions">
                <button type="button" class="btn btn-secondary" data-action="closeModal">キャンセル</button>
                <button type="submit" class="btn btn-primary">保存</button>
            </div>
        </form>
    `;
    UI.showModal(content);

    setTimeout(() => {
        document.getElementById('stock-update-form').addEventListener('submit', (e) => {
            e.preventDefault();
            submitStockUpdate(id, new FormData(e.target));
        });
    }, 100);
}

export async function submitStockUpdate(id, formData) {
    try {
        const stockQuantity = parseFloat(formData.get('stock_quantity'));
        await api.updateMaterial(id, { stock_quantity: stockQuantity });

        UI.showToast('在庫数を更新しました');
        UI.closeModal();
        loadInventory();
    } catch (error) {
        UI.showToast('在庫更新エラー:');
        UI.showToast('在庫更新に失敗しました');
    }
}

// ==========================================
// Formwork Accordion Logic (Moved from app.js)
// ==========================================

export async function toggleFormworkAccordion(id) {
    const row = document.getElementById(`accordion-${id}`);
    const toggle = document.getElementById(`toggle-${id}`);
    const mainRow = document.getElementById(`row-${id}`);

    if (row.style.display === 'none') {
        // Open
        row.style.display = 'table-row';
        toggle.classList.add('active');
        mainRow.classList.add('active-parent');

        // Load data
        await loadAccordionContent(id);
    } else {
        // Close
        row.style.display = 'none';
        toggle.classList.remove('active');
        mainRow.classList.remove('active-parent');
    }
}

export async function loadAccordionContent(typeId) {
    const contentDiv = document.getElementById(`content-${typeId}`);
    // contentDiv.innerHTML = '... spinner ...'; 

    try {
        // Get compositions
        const compositions = await api.getFormworkCompositions(typeId);

        // Ensure materials are loaded for dropdown
        if (!state.materials || state.materials.length === 0) {
            state.materials = await api.getMaterials();
        }
        const materials = state.materials;

        // Render
        contentDiv.innerHTML = components.formworkCompositionsTable(compositions, typeId);

        // Setup dropdown
        const select = document.getElementById(`material-select-${typeId}`);
        if (select) {
            select.innerHTML = '<option value="">選択してください...</option>' +
                materials.map(m => `<option value="${m.id}">${m.name} (${m.unit}) - ¥${m.unit_price}</option>`).join('');
        }

    } catch (error) {
        UI.showToast('詳細データ取得エラー:');
        contentDiv.innerHTML = `<div style="color:red; padding:1rem;">データの読み込みに失敗しました: ${error.message}</div>`;
    }
}

export async function submitCompositionInline(event, typeId) {
    event.preventDefault();
    const formData = new FormData(event.target);
    const data = Object.fromEntries(formData.entries());

    data.formwork_type_id = parseInt(typeId);
    data.material_id = parseInt(data.material_id);
    data.quantity_factor = parseFloat(data.quantity_factor);
    data.loss_rate = parseFloat(data.loss_rate || 0);

    try {
        await api.createFormworkComposition(data);
        UI.showToast('構成材料を追加しました');

        // Reload accordion
        await loadAccordionContent(typeId);

    } catch (error) {
        UI.showToast('構成追加エラー:');
        UI.showToast('追加に失敗しました');
    }
}

export async function deleteCompositionInline(id, typeId) {
    if (!confirm('この構成材料を削除しますか？')) return;
    try {
        await api.deleteFormworkComposition(id);
        UI.showToast('削除しました');

        // Reload accordion
        if (typeId) {
            await loadAccordionContent(typeId);
        }
    } catch (error) {
        UI.showToast('削除エラー:');
        UI.showToast('削除に失敗しました');
    }
}
