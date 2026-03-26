
import { drawing } from '../drawing.js';
import * as UI from './ui.js';
import { state } from './state.js';
import { selectEstimation } from './estimation_manager.js';

// Global / Module state
let fwDrawingContext = null;
let lastCanvasObj = null;
let currentLayoutSummary = null;
let currentEstimationId = null;
let currentCadItems = [];

// ==========================================
// Canvas & Basic Drawing
// ==========================================

export async function loadDrawingOnCanvas(drawingId) {
    const canvas = document.getElementById('estimation-drawing-canvas');
    const container = document.getElementById('drawing-container');
    if (!canvas || !container) return;

    // Canvasサイズ設定
    canvas.width = container.clientWidth;
    canvas.height = container.clientHeight; // 暫定

    const ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, canvas.width, canvas.height);

    // スタイル設定
    ctx.fillStyle = '#ffffff';
    ctx.fillRect(0, 0, canvas.width, canvas.height);

    // グリッド描画
    drawGrid(ctx, canvas.width, canvas.height);

    // 壁の矩形を描画 (Mockデータ)
    ctx.strokeStyle = '#000000';
    ctx.lineWidth = 2;
    ctx.strokeRect(100, 100, 300, 200);

    ctx.font = '14px sans-serif';
    ctx.fillStyle = '#000000';
    ctx.fillText('1F 平面図 (Mock)', 110, 120);

    // 該当図面の積算データを右ペインにロード
    // Mock: 自動的に「壁」と「スラブ」の積算データがあることにする
    const mockItems = [
        { id: 1, name: 'X1通り 躯体壁', quantity: 45.5, unit: 'm2', unit_price: 3500 },
        { id: 2, name: 'Y2通り 躯体壁', quantity: 30.2, unit: 'm2', unit_price: 3500 }
    ];

    const listContent = document.getElementById('estimation-list-content');
    listContent.innerHTML = `
        <div style="font-size: 0.85rem; color: #64748b; margin-bottom: 1rem;">
            <i class="fas fa-info-circle"></i> 図面から自動抽出された積算候補
        </div>
    ` + mockItems.map(item => `
        <div class="estimation-item-card" data-action="highlightOnCanvas" data-params="${item.id}">
            <div style="display: flex; justify-content: space-between;">
                <span style="font-weight: 600;">${item.name}</span>
                <span class="badge badge-primary">自動</span>
            </div>
            <div style="display: flex; justify-content: space-between; margin-top: 0.5rem; color: #475569;">
                <span>${item.quantity} ${item.unit}</span>
                <span>¥${(item.quantity * item.unit_price).toLocaleString()}</span>
            </div>
        </div>
    `).join('');

    // 合計金額更新
    const total = mockItems.reduce((sum, i) => sum + (i.quantity * i.unit_price), 0);
    document.getElementById('total-estimation-amount').textContent = `¥${total.toLocaleString()}`;
}

export function drawGrid(ctx, w, h) {
    ctx.strokeStyle = '#e2e8f0';
    ctx.lineWidth = 1;
    const step = 50;
    for (let x = 0; x < w; x += step) {
        ctx.beginPath();
        ctx.moveTo(x, 0);
        ctx.lineTo(x, h);
        ctx.stroke();
    }
    for (let y = 0; y < h; y += step) {
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(w, y);
        ctx.stroke();
    }
}

// ==========================================
// Panel Layout Simulator (Legacy/Alternative)
// Renamed from the first `showFormworkCalculator` definition
// ==========================================

export function showPanelLayoutSimulator(estimationId) {
    if (!estimationId) return;
    currentEstimationId = estimationId;

    const content = `
        <h3>📐 型枠パネル割付シミュレーション</h3>
        <p style="color: #64748b; font-size: 0.9rem;">壁の寸法を入力すると、必要なパネル枚数を自動計算し、積算明細に追加します。</p>
        <div style="background: #f8fafc; padding: 1rem; border-radius: 8px; margin-bottom: 1rem;">
            <div style="display: flex; gap: 1rem; align-items: flex-end;">
                <div class="form-group" style="margin-bottom: 0;">
                    <label>幅 (W) m</label>
                    <input type="number" id="fw-calc-w" placeholder="3.6" class="input" step="0.01" value="3.6">
                </div>
                <div class="form-group" style="margin-bottom: 0;">
                    <label>高さ (H) m</label>
                    <input type="number" id="fw-calc-h" placeholder="2.4" class="input" step="0.01" value="2.4">
                </div>
                <button data-action="runPanelSimulation" class="btn btn-primary">割付計算実行</button>
            </div>
        </div>
        
        <div id="fw-drawing-container" style="width: 100%; height: 400px; border: 1px solid #e2e8f0; background: white; position: relative;">
            <canvas id="fw-canvas"></canvas>
        </div>
        
        <div id="fw-calc-result" style="margin-top: 1rem; padding: 1rem; background: #fffbeb; border: 1px solid #fcd34d; border-radius: 8px; display: none;">
            <!-- 結果表示エリア -->
        </div>
    `;

    UI.showModal(content);

    // Canvas初期化 (Modal描画後)
    setTimeout(() => {
        fwDrawingContext = drawing.initCanvas('fw-canvas', 'fw-drawing-container');
    }, 100);
}

export function runPanelSimulation() {
    const w = parseFloat(document.getElementById('fw-calc-w').value);
    const h = parseFloat(document.getElementById('fw-calc-h').value);
    if (!w || !h) {
        UI.showToast('幅と高さを入力してください');
        return;
    }

    // 1. 割付計算 (drawing.js)
    const layout = drawing.calculateLayout(w, h);

    // 2. 描画
    if (fwDrawingContext) {
        drawing.drawLayout(
            fwDrawingContext.ctx,
            layout,
            fwDrawingContext.canvas.width,
            fwDrawingContext.canvas.height
        );
    }

    // 3. 集計 (Breakdown)
    const summary = {};
    layout.panels.forEach(p => {
        const name = `塗装パネル ${p.w}x${p.h}`; // マスタ名に合わせる("パネル" -> "塗装パネル"等)
        summary[name] = (summary[name] || 0) + 1;
    });

    // 4. 結果表示 & 保存ボタン
    let html = '<h4>🏗️ 必要な部材 (自動算出)</h4><ul style="margin: 0.5rem 0; padding-left: 1.5rem;">';
    for (const [name, count] of Object.entries(summary)) {
        html += `<li><b>${name}</b>: ${count} 枚</li>`;
    }
    html += '</ul>';

    currentLayoutSummary = summary;

    html += `
        <div style="margin-top: 1rem; text-align: right;">
            <button data-action="saveLayoutResult" class="btn btn-success">
                📥 この内容を積算明細に追加
            </button>
        </div>
    `;

    const resultDiv = document.getElementById('fw-calc-result');
    resultDiv.style.display = 'block';
    resultDiv.innerHTML = html;
}

export async function saveLayoutResult() {
    if (!currentLayoutSummary || !currentEstimationId) return;

    try {
        // 1. マスタ取得 (ID解決用)
        const materials = await api.getMaterials();

        // 2. ループ登録
        for (const [name, count] of Object.entries(currentLayoutSummary)) {

            const matched = materials.find(m => m.name.includes(name) || name.includes(m.name));
            const materialId = matched ? matched.id : null;

            await api.createEstimationItem(currentEstimationId, {
                item_type: 'material',
                name: name,
                quantity: count,
                unit: '枚',
                unit_price: matched ? matched.unit_price : 0, // マスタ単価があれば採用
                material_id: materialId,
                remarks: 'パネル割付シミュレーションより'
            });
        }

        UI.showToast('積算明細に追加しました');
        UI.closeModal();
        UI.showToast('積算明細に追加しました');
        UI.closeModal();
        if (currentEstimationId) {
            selectEstimation(currentEstimationId);
        }

    } catch (error) {
        UI.showToast('明細追加エラー:');
        UI.showToast('追加に失敗しました');
    }
}


// ==========================================
// Formwork Area Calculator (Main)
// ==========================================

export async function showFormworkCalculator(estimationId) {
    console.log('Entering showFormworkCalculator', { estimationId });
    try {
        // if not loaded, try to load? Or rely on app.js?
        // Let's defer to api to get types if missing.
        if (!state.formworkTypes || state.formworkTypes.length === 0) {
            console.log('Loading formwork types...');
            try {
                state.formworkTypes = await api.getFormworkTypes();
            } catch (e) {
                console.warn('Failed to load formwork types', e);
            }
        }

        console.log('Opening modal with types:', state.formworkTypes);
        console.log('Components available:', !!window.components);

        const content = window.components.formworkCalculatorForm(estimationId, state.formworkTypes || []);
        console.log('Modal content generated, length:', content.length);

        UI.showModal(content);

        setTimeout(() => {
            const form = document.getElementById('formwork-calculator-form');
            if (form) {
                form.addEventListener('submit', (e) => submitFormworkCalculation(e));
            } else {
                console.error('Form element not found after modal open');
            }
            updateFormworkCalculatorFields();
        }, 100);
    } catch (error) {
        console.error('Error in showFormworkCalculator:', error);
        UI.showToast('Error: ' + error.message, 'error');
    }
}

export function updateFormworkCalculatorFields() {
    const select = document.getElementById('fw-calc-type-select');
    if (!select) return;
    const typeCode = select.value;
    const container = document.getElementById('fw-calc-dimensions');
    let html = '';

    if (typeCode === 'wall') {
        html = `
            <div class="form-group"><label>長さ (m)</label><input type="number" step="0.01" name="length" required></div>
            <div class="form-group"><label>高さ (m)</label><input type="number" step="0.01" name="height" required></div>
        `;
    } else if (typeCode === 'column') {
        html = `
            <div class="form-group"><label>幅 (Width) (mm)</label><input type="number" step="1" name="width" required></div>
            <div class="form-group"><label>奥行 (Depth) (mm)</label><input type="number" step="1" name="depth" required></div>
            <div class="form-group"><label>高さ (m)</label><input type="number" step="0.01" name="height" required></div>
        `;
    } else if (typeCode === 'beam') {
        html = `
            <div class="form-group"><label>幅 (Width) (mm)</label><input type="number" step="1" name="width" required></div>
            <div class="form-group"><label>高さ (Height) (mm)</label><input type="number" step="1" name="height" required></div>
            <div class="form-group"><label>長さ (m)</label><input type="number" step="0.01" name="length" required></div>
        `;
    } else if (typeCode === 'slab') {
        html = `
            <div class="form-group"><label>面積 (m²)</label><input type="number" step="0.01" name="area" required></div>
        `;
    } else if (typeCode === 'stairs') {
        html = `
            <div class="form-group"><label>幅 (m)</label><input type="number" step="0.01" name="width" required></div>
            <div class="form-group"><label>水平長さ (m)</label><input type="number" step="0.01" name="length" required></div>
            <div class="form-group"><label>高さ (m)</label><input type="number" step="0.01" name="height" required></div>
            <div class="form-group"><label>段数</label><input type="number" step="1" name="step_count" required></div>
        `;
    }

    container.innerHTML = html;
}

export async function calculateFormworkArea(formworkTypeCode, dimensions) {
    try {
        const result = await api.calculateFormworkArea({
            formwork_type_code: formworkTypeCode,
            dimensions: dimensions
        });
        return result;
    } catch (error) {
        UI.showToast('面積計算エラー:');
        UI.showToast('面積計算に失敗しました');
        return null;
    }
}

export async function calculateFormworkAreaPreview() {
    const form = document.getElementById('formwork-calculator-form');
    const formData = new FormData(form);
    const data = Object.fromEntries(formData.entries());
    const typeCode = data.formwork_type_code;

    // 寸法データの構築
    const dimensions = {};
    if (typeCode === 'wall') {
        dimensions.length = parseFloat(data.length);
        dimensions.height = parseFloat(data.height);
    } else if (typeCode === 'column') {
        dimensions.width = parseFloat(data.width);
        dimensions.depth = parseFloat(data.depth);
        dimensions.height = parseFloat(data.height);
    } else if (typeCode === 'beam') {
        dimensions.width = parseFloat(data.width);
        dimensions.height = parseFloat(data.height);
        dimensions.length = parseFloat(data.length);
    } else if (typeCode === 'slab') {
        dimensions.area = parseFloat(data.area);
    } else if (typeCode === 'stairs') {
        dimensions.width = parseFloat(data.width);
        dimensions.length = parseFloat(data.length);
        dimensions.height = parseFloat(data.height);
        dimensions.step_count = parseInt(data.step_count);
    }

    const result = await calculateFormworkArea(typeCode, dimensions);
    if (result) {
        document.getElementById('fw-calc-result-area').textContent = `${result.area} m²`;
        document.getElementById('fw-calc-formula').textContent = result.formula_used;
    }
    return { result, dimensions };
}

export async function submitFormworkCalculation(event) {
    event.preventDefault();

    const preview = await calculateFormworkAreaPreview();
    if (!preview || !preview.result) return;

    const form = document.getElementById('formwork-calculator-form');
    const formData = new FormData(form);
    const estimationId = formData.get('estimation_id');
    const name = formData.get('name');
    const typeCode = formData.get('formwork_type_code');
    const addMethod = formData.get('add_method');

    // We need formworkTypes. Assuming state.formworkTypes is loaded.
    const formworkTypes = state.formworkTypes || [];

    // 材料分解ロジック
    if (addMethod === 'breakdown') {
        try {
            const breakdownRequest = {
                formwork_type_id: (formworkTypes.find(t => t.code === typeCode) && formworkTypes.find(t => t.code === typeCode).id),
                area: parseFloat(preview.result.area)
            };

            if (!breakdownRequest.formwork_type_id) {
                throw new Error('Formwork Type ID not found');
            }

            const breakdownResults = await api.calculateBreakdown(breakdownRequest);

            if (!breakdownResults || breakdownResults.length === 0) {
                alert('この部位には構成材料が登録されていません。\n「構成設定」から材料を登録してください。');
                return;
            }

            // 分解結果を全て明細に追加
            for (const result of breakdownResults) {
                const itemData = {
                    estimation_id: parseInt(estimationId),
                    item_type: 'material',
                    name: `${result.material_name} (${name})`,
                    quantity: result.quantity,
                    unit: result.unit,
                    unit_price: result.unit_price,
                    amount: result.amount,
                    remarks: result.remarks,
                    material_id: result.material_id
                };
                await api.createEstimationItem(estimationId, itemData);
            }

            // Accessories 
            // Phase 19 logic
            // Assuming state.materials
            const materials = state.materials || [];

            if (materials && preview.result && preview.result.area) {
                const area = parseFloat(preview.result.area);
                const accessories = [
                    { nameSearch: 'クランプ', factor: 3, unit: '個', defaultPrice: 200 },
                    { nameSearch: 'セパレータ', factor: 2.5, unit: '本', defaultPrice: 150 },
                    { nameSearch: 'フォームタイ', factor: 2.5, unit: '本', defaultPrice: 100 }
                ];

                for (const acc of accessories) {
                    const mat = materials.find(m => m.name.indexOf(acc.nameSearch) !== -1);
                    if (mat) {
                        const qty = Math.ceil(area * acc.factor);
                        await api.createEstimationItem(estimationId, {
                            item_type: 'material',
                            name: `${mat.name} (自動計算)`,
                            quantity: qty,
                            unit: mat.unit,
                            unit_price: mat.unit_price,
                            amount: qty * mat.unit_price,
                            remarks: `面積(${area.toFixed(1)}m²) × ${acc.factor}`,
                            material_id: mat.id
                        });
                    }
                }
            }

            UI.showToast('材料分解して明細に追加しました');
            UI.closeModal();
            UI.showToast('材料分解して明細に追加しました');
            UI.closeModal();
            if (estimationId) {
                selectEstimation(estimationId);
            }
            return;

        } catch (error) {
            UI.showToast('材料分解エラー:');
            UI.showToast('材料分解に失敗しました');
            return;
        }
    }

    // 積算明細に追加
    const foundType = formworkTypes.find(t => t.code === typeCode);
    const typeName = (foundType && foundType.name) || typeCode;

    const itemData = {
        estimation_id: parseInt(estimationId),
        item_type: 'material',
        name: `${name} (${typeName})`,
        quantity: parseFloat(preview.result.area),
        unit: 'm2',
        unit_price: 0,
        amount: 0,
        remarks: `寸法から計算: ${preview.result.formula_used}`,
        formwork_type_id: (formworkTypes.find(t => t.code === typeCode) && formworkTypes.find(t => t.code === typeCode).id),
        dimensions: preview.dimensions,
        area: parseFloat(preview.result.area)
    };

    try {
        await api.createEstimationItem(estimationId, itemData);
        UI.showToast('型枠面積を明細に追加しました');
        UI.closeModal();
        UI.showToast('型枠面積を明細に追加しました');
        UI.closeModal();
        if (estimationId) {
            selectEstimation(estimationId);
        }
    } catch (error) {
        UI.showToast('面積追加エラー:');
        UI.showToast('追加に失敗しました');
    }
}

// ==========================================
// Drawing Preview & CAD
// ==========================================

export function showPanelLayoutPreview() {
    const form = document.getElementById('formwork-calculator-form');
    const formData = new FormData(form);
    const data = Object.fromEntries(formData.entries());

    let width = 0;
    let height = 0;

    if (data.formwork_type_code === 'wall') {
        width = parseFloat(data.length);
        height = parseFloat(data.height);
    } else if (data.formwork_type_code === 'slab') {
        const area = parseFloat(data.area);
        const side = Math.sqrt(area);
        width = side;
        height = side;
    } else if (data.formwork_type_code === 'column') {
        width = parseFloat(data.width) / 1000;
        height = parseFloat(data.height);
    } else if (data.formwork_type_code === 'beam') {
        width = parseFloat(data.length);
        height = parseFloat(data.height) / 1000;
    }

    openDrawingModalWithLayout(width, height);
}

export function openDrawingModalWithLayout(width, height) {
    if (!width || !height) {
        UI.showToast('寸法を正しく入力してください');
        return;
    }

    UI.showModal(components.drawingModal());

    setTimeout(() => {
        const canvasObj = drawing.initCanvas('layout-canvas', 'drawing-container');
        if (canvasObj) {
            const layout = drawing.calculateLayout(width, height);
            drawing.drawLayout(canvasObj.ctx, layout, canvasObj.canvas.width, canvasObj.canvas.height);
            lastCanvasObj = canvasObj;
        }
    }, 100);
}

export function showStandalonePanelLayout() {
    UI.showModal(components.standalonePanelLayoutForm());
    loadProjectsForCad();
}

export async function loadProjectsForCad() {
    try {
        const projects = await api.getProjects();
        const select = document.getElementById('cad-project-select');
        if (!select) return;

        select.innerHTML = '<option value="">プロジェクトを選択...</option>' +
            projects.map(p => `<option value="${p.id}">${p.name}</option>`).join('');
    } catch (e) {
        console.error(e);
    }
}

export async function loadEstimationsForCad(projectId) {
    const estSelect = document.getElementById('cad-estimation-select');
    const itemSelect = document.getElementById('cad-item-select');
    estSelect.innerHTML = '<option value="">読み込み中...</option>';
    estSelect.disabled = true;
    itemSelect.innerHTML = '<option value="">アイテムを選択...</option>';
    itemSelect.disabled = true;

    if (!projectId) {
        estSelect.innerHTML = '<option value="">積算区分を選択...</option>';
        return;
    }

    try {
        const estimations = await api.getEstimations(projectId);
        estSelect.innerHTML = '<option value="">積算区分を選択...</option>' +
            estimations.map(e => `<option value="${e.id}">${e.name}</option>`).join('');
        estSelect.disabled = false;
    } catch (e) {
        console.error(e);
        estSelect.innerHTML = '<option value="">エラー</option>';
    }
}

export async function loadItemsForCad(estimationId) {
    const itemSelect = document.getElementById('cad-item-select');
    itemSelect.innerHTML = '<option value="">読み込み中...</option>';
    itemSelect.disabled = true;

    if (!estimationId) {
        itemSelect.innerHTML = '<option value="">アイテムを選択...</option>';
        return;
    }

    try {
        const estimation = await api.getEstimation(estimationId);
        const items = estimation.items || [];

        currentCadItems = items.filter(i => i.dimensions && Object.keys(i.dimensions).length > 0);

        itemSelect.innerHTML = '<option value="">アイテムを選択...</option>' +
            currentCadItems.map(i => `<option value="${i.id}">${i.name}</option>`).join('');
        itemSelect.disabled = false;
    } catch (e) {
        console.error(e);
        itemSelect.innerHTML = '<option value="">エラー</option>';
    }
}

export function fillCadFormFromItem(itemId) {
    if (!itemId || !currentCadItems) return;

    const item = currentCadItems.find(i => i.id == itemId);
    if (!item || !item.dimensions) return;

    const dim = item.dimensions;
    let typeCode = 'wall';

    if (dim.width && dim.depth && dim.height) typeCode = 'column';
    if (dim.area) typeCode = 'slab';

    const typeSelect = document.getElementById('cad-type-select');
    typeSelect.value = typeCode;
    updateStandalonePanelFields(typeCode);

    setTimeout(() => {
        const container = document.getElementById('standalone-panel-fields');
        const inputs = container.querySelectorAll('input');

        inputs.forEach(input => {
            const name = input.name;
            if (dim[name] !== undefined) {
                input.value = dim[name];
            }
        });

        UI.showToast('寸法を読み込みました');
    }, 50);
}

export function updateStandalonePanelFields(type) {
    const container = document.getElementById('standalone-panel-fields');
    let html = '';
    if (type === 'wall') {
        html = `<div class="form-group"><label>長さ (m)</label><input type="number" step="0.01" name="length" placeholder="例: 5.4" required></div>
                <div class="form-group"><label>高さ (m)</label><input type="number" step="0.01" name="height" placeholder="例: 2.7" required></div>`;
    } else if (type === 'slab') {
        html = `<div class="form-group"><label>幅 (m)</label><input type="number" step="0.01" name="width" placeholder="例: 4.0" required></div>
                <div class="form-group"><label>奥行 (m)</label><input type="number" step="0.01" name="depth" placeholder="例: 3.0" required></div>`;
    } else if (type === 'column') {
        html = `<div class="form-group"><label>幅 (mm)</label><input type="number" step="1" name="width" placeholder="例: 600" required></div>
                <div class="form-group"><label>高さ (m)</label><input type="number" step="0.01" name="height" placeholder="例: 3.5" required></div>`;
    }
    container.innerHTML = html;
}

export function previewStandalonePanelLayout() {
    const form = document.getElementById('standalone-panel-form');
    const formData = new FormData(form);
    const data = Object.fromEntries(formData.entries());
    const type = data.formwork_type_code;

    let width = 0;
    let height = 0;

    if (type === 'wall') {
        width = parseFloat(data.length);
        height = parseFloat(data.height);
    } else if (type === 'slab') {
        width = parseFloat(data.width);
        height = parseFloat(data.depth);
    } else if (type === 'column') {
        width = parseFloat(data.width) / 1000;
        height = parseFloat(data.height);
    }

    openDrawingModalWithLayout(width, height);
}

export function closeDrawingModal() {
    UI.closeModal();
}

export function exportDrawing(format) {
    if (!lastCanvasObj) return;

    if (format === 'png') {
        const link = document.createElement('a');
        link.download = 'panel_layout.png';
        link.href = lastCanvasObj.canvas.toDataURL();
        link.click();
    } else if (format === 'dxf') {
        UI.showToast('DXF出力は現在開発中です');
    }
}
