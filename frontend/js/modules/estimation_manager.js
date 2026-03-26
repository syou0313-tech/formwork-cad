import { state } from './state.js';
import * as UI from './ui.js';
import { showMaterialForm } from './master_data_manager.js';
import { KnowledgeManager } from './knowledge_manager.js';

export async function loadEstimations() {
    const projectId = document.getElementById('project-select').value;
    const listContainer = document.getElementById('estimations-list');
    const detailContainer = document.getElementById('estimation-detail');

    // Update global state
    state.currentProjectId = projectId;


    if (!projectId) {
        listContainer.innerHTML = '<p class="placeholder">プロジェクトを選択してください</p>';
        detailContainer.innerHTML = '<p class="placeholder">左側から積算区分を選択してください</p>';
        state.estimations = [];
        return;
    }

    try {
        const response = await api.getEstimations(projectId);
        state.estimations = response.estimations || [];

        // リスト描画
        listContainer.innerHTML = state.estimations.map(e => components.estimationListItem(e)).join('');

        // 詳細クリア
        detailContainer.innerHTML = '<p class="placeholder">左側から積算区分を選択してください</p>';

    } catch (error) {
        UI.showToast('積算データ読み込みエラー:');
        UI.showToast('データの読み込みに失敗しました');
    }
}

export function showEstimationForm(currentProjectId) {
    if (!currentProjectId) {
        UI.showToast('プロジェクトを選択してください');
        return;
    }
    UI.showModal(components.estimationForm(currentProjectId));

    setTimeout(() => {
        const form = document.getElementById('estimation-form');
        if (form) {
            form.addEventListener('submit', (e) => submitEstimationForm(e, currentProjectId));
        }
    }, 100);
}

export async function submitEstimationForm(event, projectId) {
    event.preventDefault();
    const formData = new FormData(event.target);
    const data = Object.fromEntries(formData.entries());

    try {
        await api.createEstimation(projectId, data);
        UI.showToast('積算区分を作成しました');
        UI.closeModal();
        await loadEstimations();
    } catch (error) {
        UI.showToast('積算区分作成エラー:');
        UI.showToast('作成に失敗しました');
    }
}

export async function selectEstimation(estimationId, event = null) {
    state.currentEstimationId = estimationId;

    // アクティブ状態を更新
    document.querySelectorAll('.estimation-item').forEach(item => {
        item.classList.remove('active');
    });

    // eventがある場合のみ、クリックされた要素をアクティブにする
    if (event && event.target) {
        event.target.closest('.estimation-item').classList.add('active');
    }

    try {
        const estimation = await api.getEstimation(estimationId);
        document.getElementById('estimation-detail').innerHTML = components.estimationDetail(estimation);
    } catch (error) {
        UI.showToast('積算詳細読み込みエラー:');
        UI.showToast('詳細の読み込みに失敗しました');
    }
}

export function showItemForm(estimationId) {
    UI.showModal(components.itemForm(estimationId));

    setTimeout(() => {
        const form = document.getElementById('item-form');
        if (form) {
            form.addEventListener('submit', (e) => submitItemForm(e, estimationId));

            // Phase 6: Core Knowledge Integration (Auto-complete)
            const nameInput = form.querySelector('input[name="name"]');
            if (nameInput) {
                nameInput.addEventListener('blur', (e) => {
                    const term = e.target.value.trim();
                    if (!term) return;

                    const match = KnowledgeManager.findMatchingElement(term);
                    if (match) {
                        console.log('Knowledge Match:', match);
                        const priceInput = form.querySelector('input[name="unit_price"]');
                        // const unitInput = form.querySelector('select[name="unit"]'); // If selectable

                        if (priceInput && !priceInput.value) {
                            priceInput.value = (match.price && match.price.unit_price) || 0;
                            UI.showToast(`マスタ適合: ${match.name} (単価: ${(match.price && match.price.unit_price)})`);
                        }
                    }
                });
            }
        }
    }, 100);
}

export async function submitItemForm(event, estimationId) {
    event.preventDefault();
    const formData = new FormData(event.target);
    const data = Object.fromEntries(formData.entries());

    // 数値型に変換
    data.quantity = parseFloat(data.quantity);
    data.unit_price = parseFloat(data.unit_price);
    data.amount = data.quantity * data.unit_price;

    try {
        await api.createEstimationItem(estimationId, data);
        UI.showToast('明細を追加しました');
        UI.closeModal();
        await selectEstimation(estimationId);

        // === 自動材料マスタ登録機能 (Phase 13) ===
        // 材料で、かつ名前がマスタに存在しない場合、登録を提案する
        // Note: state.materials, showMaterialForm access needs checking. 
        // Ideally should assume app.materials or pass it. 
        // For refactoring, we might need a way to access materials from state if it's stored there, 
        // or re-fetch. Since materials are master data, let's assume we can fetch or use state.
        // Assuming app.materials was migrated to state.materials or we fetch it.
        // Based on app.js: this.materials. 

        // Let's defer master data logic or keep it simple.
        // Accessing global app functions from here is tricky if we want full decoupling.
        // But for now, if materials are in state, fine. If not, we might skip or re-implement.

        // Checking app.js again: loadMaterials() sets this.materials.
        // We haven't moved Master Data yet. So 'this.materials' refers to app instance.
        // We will temporarily comment out this advanced feature or reference app.materials if global.
        // Given 'app' is global, we can use `app.materials`.

        if (data.item_type === 'material' && state.materials) {
            const normalizedName = data.name.trim();
            const exists = state.materials.some(m => m.name === normalizedName);

            if (!exists) {
                if (confirm(`新しい材料「${normalizedName}」が見つかりました。\nマスタに登録して、次回から入力の手間を省きますか？`)) {
                    showMaterialForm({
                        name: normalizedName,
                        unit: data.unit,
                        unit_price: data.unit_price,
                        category: '未分類'
                    });
                }
            }
        }
        // ===========================================

    } catch (error) {
        UI.showToast('明細追加エラー:');
        UI.showToast('追加に失敗しました');
        console.error(error);
    }
}

export async function deleteItem(estimationId, itemId) {
    if (!confirm('この明細を削除しますか？')) return;

    try {
        await api.deleteEstimationItem(estimationId, itemId);
        UI.showToast('明細を削除しました');
        await selectEstimation(estimationId);
    } catch (error) {
        UI.showToast('明細削除エラー:');
        UI.showToast('削除に失敗しました');
    }
}

export async function calculateEstimation(estimationId) {
    if (!estimationId) {
        UI.showToast('積算区分を選択してください');
        return;
    }

    try {
        const result = await api.calculateEstimation(estimationId);
        UI.showToast('計算が完了しました');
        await selectEstimation(estimationId);
    } catch (error) {
        UI.showToast('計算エラー:');
        UI.showToast('計算に失敗しました');
    }
}
