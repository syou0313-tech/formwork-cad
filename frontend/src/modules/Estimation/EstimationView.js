/**
 * Estimation View
 * Displays aggregated data from Digital Takeoff
 */
import { App } from '../../core/main.js';
import { UIManager } from '../../core/UIManager.js';
import { Store } from '../../core/Store.js';
import { EstimationService } from './EstimationService.js';
import { API } from '../../core/API.js';

export default {
    mount(container) {
        console.log("[EstimationView] Mounting...");
        container.innerHTML = `
            <div class="h-full flex flex-col p-6 overflow-y-auto">
                <header class="mb-6 flex justify-between items-center">
                    <div>
                        <h2 class="text-2xl font-bold text-slate-800">積算集計 (Estimation)</h2>
                        <p class="text-slate-500">デジタル拾いデータの集計結果</p>
                    </div>
                    <div class="flex space-x-2">
                        <button id="btn-export-pdf" class="px-4 py-2 bg-slate-700 text-white rounded hover:bg-slate-800 shadow flex items-center space-x-2">
                            <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 10v6m0 0l-3-3m3 3l3-3m2 8H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z"></path></svg>
                            <span>PDF出力</span>
                        </button>
                        <button id="btn-export-excel" class="px-4 py-2 bg-green-600 text-white rounded hover:bg-green-700 shadow flex items-center space-x-2">
                            <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 10v6m0 0l-3-3m3 3l3-3m2 8H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z"></path></svg>
                            <span>Excel出力</span>
                        </button>
                        <button id="btn-refresh" class="px-4 py-2 bg-blue-600 text-white rounded hover:bg-blue-700 shadow flex items-center space-x-2">
                            <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15"></path></svg>
                            <span>最新データ取得</span>
                        </button>
                    </div>
                </header>

                <div id="print-area">
                    <!-- Summary Cards -->
                    <div class="grid grid-cols-1 md:grid-cols-4 gap-4 mb-6">
                        <div class="bg-white p-4 rounded-lg shadow border border-slate-100">
                            <h4 class="text-xs font-bold text-slate-400 uppercase">総面積 (Total Area)</h4>
                            <p id="sum-area" class="text-2xl font-bold text-slate-800 mt-1">0.00 <span class="text-sm font-normal text-slate-500">m²</span></p>
                        </div>
                        <div class="bg-white p-4 rounded-lg shadow border border-slate-100">
                            <h4 class="text-xs font-bold text-slate-400 uppercase">総延長 (Total Length)</h4>
                            <p id="sum-length" class="text-2xl font-bold text-slate-800 mt-1">0.00 <span class="text-sm font-normal text-slate-500">m</span></p>
                        </div>
                        <!-- Cost Summary -->
                        <div class="bg-white p-4 rounded-lg shadow border border-slate-100">
                            <h4 class="text-xs font-bold text-slate-400 uppercase">概算見積額 (Est. Cost)</h4>
                            <p id="sum-cost" class="text-2xl font-bold text-emerald-600 mt-1">¥0</p>
                        </div>
                    </div>

                    <!-- Detail Table -->
                    <div class="bg-white rounded-lg shadow border border-slate-200 overflow-hidden flex-1">
                        <table class="w-full text-left border-collapse">
                            <thead class="bg-slate-50 text-slate-500 text-xs uppercase font-semibold">
                                <tr>
                                    <th class="px-4 py-3 border-b">Category</th>
                                    <th class="px-4 py-3 border-b">Used Material</th> <!-- Changed Label -->
                                    <th class="px-4 py-3 border-b">Label</th>
                                    <th class="px-4 py-3 border-b text-right">Value</th>
                                    <th class="px-4 py-3 border-b">Unit</th>
                                    <th class="px-4 py-3 border-b text-right">単価 (@)</th>
                                    <th class="px-4 py-3 border-b text-right">金額</th>
                                </tr>
                            </thead>
                            <tbody id="estimation-tbody" class="text-sm text-slate-700 divide-y divide-slate-100">
                                <tr>
                                    <td colspan="7" class="px-4 py-8 text-center text-slate-400">
                                        データがありません。「デジタル拾い」で図面を作成してください。
                                    </td>
                                </tr>
                            </tbody>
                        </table>
                    </div>
                </div> <!-- End print-area -->
            </div>
        `;

        this.bindEvents();
    },

    bindEvents() {
        const btnRefresh = document.getElementById('btn-refresh');
        if (btnRefresh) btnRefresh.onclick = () => this.loadData();

        const btnExport = document.getElementById('btn-export-pdf');
        if (btnExport) btnExport.onclick = () => this.downloadPDF();

        const btnExcel = document.getElementById('btn-export-excel');
        if (btnExcel) btnExcel.onclick = () => this.downloadExcel();

        // Initial load
        this.loadData();
    },

    async downloadExcel() {
        if (!this.currentItems || this.currentItems.length === 0) {
            UIManager.showToast('出力するデータがありません', 'warning');
            return;
        }

        const project = Store.get(s => s.currentProject);
        const title = project ? project.name : 'Estimation';

        const payload = {
            project_title: title,
            items: this.currentItems.map(item => ({
                name: item.label,
                category: item.category,
                quantity: item.value,
                unit: item.unit,
                unit_price: item.unitPrice,
                amount: item.cost,
                remarks: item.materialName
            }))
        };

        try {
            UIManager.showToast('Excelを作成中...', 'info');
            await API.download('/export/excel', payload, `estimation_${Date.now()}.xlsx`);
            UIManager.showToast('ダウンロードが完了しました', 'success');
        } catch (e) {
            console.error(e);
            // Error toast handled in API.js
        }
    },

    async downloadPDF() {
        if (!this.currentItems || this.currentItems.length === 0) {
            UIManager.showToast('出力するデータがありません', 'warning');
            return;
        }

        const project = Store.get(s => s.currentProject);
        if (!project) {
            UIManager.showToast('プロジェクトが選択されていません', 'error');
            return;
        }

        try {
            UIManager.showToast('見積データを保存中...', 'info');

            // 1. Save Snapshot to DB (Create Estimation Record)
            const estimationId = await EstimationService.saveQuotationSnapshot(project.id, this.currentItems);

            // 2. Open Preview via new GET Endpoint (Single Source of Truth)
            UIManager.showToast('プレビューを作成中...', 'info');
            // Use full path if strictly needed, but relative usually works with proxy. 
            // However, here we are opening a browser window, so we need the full URL relative to origin.
            const url = `/api/export/quotations/${estimationId}`;
            const newWindow = window.open(url, '_blank');

            if (!newWindow) {
                UIManager.showToast('ポップアップがブロックされました', 'error');
            }

        } catch (e) {
            console.error("[EstimationView] PDF Error:", e);
            UIManager.showToast('作成エラー: ' + e.message, 'error');
        }
    },

    async loadData() {
        // 1. Try Store (Memory)
        let canvasData = Store.get(s => s.canvasData);

        // 2. If no data in Store, try Server (Persistence)
        if (!canvasData || !canvasData.pages || Object.keys(canvasData.pages).length === 0) {
            const currentProject = Store.get(s => s.currentProject);
            if (currentProject) {
                try {
                    // Avoid toast spam
                    const serverData = await EstimationService.loadCanvasData(currentProject.id);
                    if (serverData) {
                        canvasData = serverData;
                        Store.update(s => ({ canvasData: serverData }));
                    }
                } catch (e) {
                    console.warn("[EstimationView] Failed to load server data", e);
                }
            }
        }

        if (!canvasData || !canvasData.pages || Object.keys(canvasData.pages).length === 0) {
            this.renderEmpty();
            return;
        }

        const calibration = canvasData.calibration;
        if (!calibration) {
            UIManager.showToast('スケール設定が行われていないため、正確な金額が出せません', 'warning');
        }

        // Aggregate Data
        const items = [];
        let totalArea = 0;
        let totalLength = 0;
        let totalCost = 0;

        // Flatten Pages
        Object.values(canvasData.pages).forEach(page => {
            if (!page.objects) return;
            page.objects.forEach(obj => {
                const isLine = obj.type === 'line';
                const isRect = obj.type === 'rect';

                if (isLine || isRect) {
                    // Re-calculate Value
                    let val = 0;
                    let unit = '';

                    if (calibration) {
                        // 1. Geometry Calc (Area/Length)
                        if (isLine) {
                            const params = obj;
                            const dx = params.x2 - params.x1;
                            const dy = params.y2 - params.y1;

                            // Use Deducted Length if available (Wall vs Column)
                            let pxLength = Math.sqrt(dx * dx + dy * dy);
                            if (params.netLengthPx !== undefined && params.netLengthPx >= 0) {
                                pxLength = params.netLengthPx;
                            } else if (params.deductedLengthPx !== undefined) {
                                pxLength = Math.max(0, pxLength - params.deductedLengthPx);
                            }

                            val = pxLength * calibration;
                            unit = 'm';
                            totalLength += val;
                        } else if (isRect) {
                            const params = obj;
                            // Priority: Use Net Area (Deducted) if available
                            if (params.netAreaPx && params.netAreaPx > 0) {
                                val = params.netAreaPx * (calibration * calibration);
                            } else {
                                const w = params.width * params.scaleX;
                                const h = params.height * params.scaleY;
                                val = (w * calibration) * (h * calibration);
                            }
                            unit = 'm²';
                            totalArea += val;
                        }

                        // 2. Material Cost Calculation (Advanced Logic)
                        let unitPrice = 0;
                        let materialName = '未設定';
                        let reuseCount = 1; // Default

                        const masterMaterials = Store.get(s => s.masterData.materials) || [];
                        let material = null;

                        // A. Direct Assignment
                        if (obj.materialId) {
                            material = masterMaterials.find(m => String(m.id) === String(obj.materialId));
                        }

                        // A-2. AI Attribute / Spec Matching (Smart Estimation)
                        if (!material) {
                            const attrs = obj.attributes || {};
                            const specs = Store.get(s => s.projectSpecs) || {};

                            // 1. Determine Concrete Strength (FC) for this object
                            // Priority: Object Attribute > Project Spec [0] > Default
                            let targetFc = attrs.fc;
                            if (!targetFc && specs.concrete_strength && specs.concrete_strength.length > 0) {
                                // If no specific FC on object, use project main FC
                                targetFc = specs.concrete_strength[0];
                            }

                            // 2. Determine Finish
                            let targetFinish = attrs.finish;
                            // Match 'Area' in Spec to Object Label? (Advanced: e.g. label="External 1")

                            // Search Logic
                            if (targetFc) {
                                // Try to find material with matching FC in name
                                // Normalize: "FC21" -> "21"
                                const fcNum = targetFc.replace(/[^0-9]/g, '');
                                if (fcNum) {
                                    const match = masterMaterials.find(m =>
                                        m.category === obj.category &&
                                        (m.name.includes(`FC${fcNum}`) || m.name.includes(`${fcNum}N`))
                                    );
                                    if (match) material = match;
                                }
                            }

                            // Reuse Logic from Spec? (Not yet implemented in Master, but could be implied by finish)
                        }

                        // B. Fallback to Category default
                        if (!material) {
                            material = masterMaterials.find(m => m.category === obj.category && m.is_default); // Assuming is_default flag or just take first
                            if (!material) material = masterMaterials.find(m => m.category === obj.category);
                        }

                        // C. Apply Logic
                        if (material) {
                            unitPrice = parseFloat(material.unit_price || 0);
                            materialName = material.name;
                            reuseCount = parseInt(material.reuse_count || 1);
                            if (reuseCount < 1) reuseCount = 1;
                        } else {
                            // Hardcoded Fallbacks
                            if (obj.category === 'wall') { unitPrice = 4500; materialName = '標準価格 (壁)'; reuseCount = 4; }
                            else if (obj.category === 'slab') { unitPrice = 3800; materialName = '標準価格 (床)'; reuseCount = 4; }
                            else if (obj.category === 'column') { unitPrice = 5200; materialName = '標準価格 (柱)'; reuseCount = 6; }
                            else if (obj.category === 'beam') { unitPrice = 6000; materialName = '標準価格 (梁)'; reuseCount = 4; }
                            else if (obj.category === 'general') { unitPrice = 3000; materialName = '標準価格 (一般)'; }
                        }

                        // 🎯 Cost Formula with Reuse Logic:
                        // Cost = (Area * UnitPrice) / ReuseCount
                        // Note: For Linear items (Wall/Beam length), unit logic might differ (m vs m2), 
                        // but assuming unit_price is per unit of measurement.

                        const actualUnitPrice = unitPrice / reuseCount;
                        const cost = Math.round(val * actualUnitPrice);
                        totalCost += cost;

                        // Append Reuse Info to Name for Clarity
                        if (reuseCount > 1) {
                            materialName += ` (転用${reuseCount}回)`;
                        }

                        items.push({
                            label: obj.label || '(無題)',
                            category: obj.category || 'general',
                            value: val,
                            unit: unit,
                            unitPrice: unitPrice,
                            cost: cost,
                            materialName: materialName
                        });
                    }
                }
            });
        });

        this.currentItems = items;
        this.renderTable(items);
        this.renderSummary(totalArea, totalLength, totalCost);
    },

    renderEmpty() {
        const tbody = document.getElementById('estimation-tbody');
        if (tbody) {
            tbody.innerHTML = `
                <tr>
                    <td colspan="7" class="px-4 py-8 text-center text-slate-400">
                        データがありません。「デジタル拾い」で図面を作成してください。
                    </td>
                </tr>
            `;
        }
        this.renderSummary(0, 0, 0);
    },

    renderSummary(area, length, cost) {
        const elArea = document.getElementById('sum-area');
        const elLen = document.getElementById('sum-length');
        const elCost = document.getElementById('sum-cost');

        if (elArea) elArea.innerHTML = `${area.toFixed(2)} <span class="text-sm font-normal text-slate-500">m²</span>`;
        if (elLen) elLen.innerHTML = `${length.toFixed(2)} <span class="text-sm font-normal text-slate-500">m</span>`;
        if (elCost) elCost.innerHTML = `¥${cost.toLocaleString()}`;
    },

    renderTable(items) {
        const tbody = document.getElementById('estimation-tbody');
        if (!tbody) return;

        if (items.length === 0) {
            this.renderEmpty();
            return;
        }

        tbody.innerHTML = items.map(item => `
            <tr class="hover:bg-slate-50">
                <td class="px-4 py-3 border-b">
                    <span class="inline-block px-2 py-0.5 rounded text-xs font-semibold bg-gray-100 text-gray-600">
                        ${item.category}
                    </span>
                </td>
                <td class="px-4 py-3 border-b text-sm text-blue-600 font-medium">${item.materialName}</td>
                 <td class="px-4 py-3 border-b text-slate-700">${item.label}</td>
                <td class="px-4 py-3 border-b text-right font-mono">${item.value.toFixed(2)}</td>
                <td class="px-4 py-3 border-b text-slate-500">${item.unit}</td>
                <td class="px-4 py-3 border-b text-right text-slate-500">¥${item.unitPrice.toLocaleString()}</td>
                <td class="px-4 py-3 border-b text-right font-bold text-slate-700">¥${item.cost.toLocaleString()}</td>
            </tr>
        `).join('');
    },

    unmount() {
        console.log("[EstimationView] Unmounted");
    }
};
