/**
 * Canvas View (UI Layer)
 * Handles DOM, Events, and delegates logic to Controller
 */
import { CanvasController } from './CanvasController.js?v=2.1';
import { UIManager } from '../../core/UIManager.js';
import { Store } from '../../core/Store.js';
import { EstimationService } from '../Estimation/EstimationService.js';
import { ProjectService } from '../Project/ProjectService.js';

export default {
    controller: null,

    async mount(container, params) {
        console.log("[CanvasView] Mounting...");

        // Ensure we have a project ID
        const currentProject = Store.get(s => s.currentProject);
        // If not set, maybe fallback to params or warn
        if (!currentProject) {
            UIManager.showToast('注意: プロジェクトが選択されていません。保存機能は制限されます。', 'warning');
        }

        // 1. Render Layout
        container.innerHTML = `
            <div class="flex h-full flex-col relative">
                <!-- Navigation Bar -->
                <div class="h-10 bg-slate-200 border-b border-slate-300 flex items-center px-4 space-x-2 overflow-x-auto" id="page-nav-bar">
                    <!-- Tabs will be injected here -->
                </div>

                <!-- Action Controls (Toolbar) -->
                <div class="h-14 bg-white border-b border-slate-200 flex items-center px-6 justify-between shadow-sm z-20">
                    <div class="flex items-center space-x-2">
                        <!-- Project Name Display -->
                        <div id="project-name-display" class="px-3 py-1.5 bg-slate-100 rounded text-sm font-medium text-slate-700 border border-slate-300">
                            <i class="ph ph-folder-open text-slate-500 mr-1"></i>
                            <span id="project-name-text">プロジェクト未選択</span>
                        </div>
                        
                        <div class="h-6 w-px bg-slate-200 mx-2"></div>
                        
                        <button id="btn-upload-pdf" class="flex items-center space-x-2 px-3 py-1.5 bg-blue-50 text-blue-600 rounded hover:bg-blue-100 transition-colors">
                            <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 16v1a3 3 0 003 3h10a3 3 0 003-3v-1m-4-8l-4-4m0 0L8 8m4-4v12"></path></svg>
                            <span class="text-sm font-medium">PDF読込</span>
                        </button>
                        <input type="file" id="inp-pdf" accept="application/pdf" class="hidden">
                        
                        <div class="h-6 w-px bg-slate-200 mx-2"></div>
                        
                        <button id="btn-ai-auto" class="flex items-center space-x-2 px-3 py-1.5 bg-indigo-50 text-indigo-600 rounded hover:bg-indigo-100 transition-colors border border-indigo-200" title="AIが図面を再解析します">
                            <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15"></path></svg>
                            <span class="text-sm font-bold">🔄 再解析</span>
                        </button>

                        <div class="h-6 w-px bg-slate-200 mx-2"></div>

                        <!-- Page Nav -->
                        <div id="page-nav" class="flex items-center space-x-2 hidden">
                            <button id="btn-prev" class="p-1 hover:bg-slate-100 rounded"><svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15 19l-7-7 7-7"></path></svg></button>
                            <span id="page-indicator" class="text-sm font-mono text-slate-600">0 / 0</span>
                            <button id="btn-next" class="p-1 hover:bg-slate-100 rounded"><svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M9 5l7 7-7 7"></path></svg></button>
                        </div>
                    </div>


                    <!-- Tools -->
                    <div class="flex items-center space-x-1 bg-slate-100 p-1 rounded-lg">
                        <button class="tool-btn p-1.5 rounded hover:bg-white hover:shadow text-slate-500" data-tool="select" title="選択">
                            <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M15 15l-2 5L9 9l11 4-5 2zm0 0l5 5M7.188 2.239l.777 2.897M5.136 7.965l-2.898-.777M13.95 4.05l-2.122 2.122m-5.657 5.656l-2.12 2.122"></path></svg>
                        </button>
                        <button class="tool-btn p-1.5 rounded hover:bg-white hover:shadow text-slate-500" data-tool="pan" title="移動 (Hand)">
                            <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M7 11.5V14m0-2.5v-6a1.5 1.5 0 113 0m-3 6a1.5 1.5 0 00-3 0v2a7.5 7.5 0 0015 0v-5a1.5 1.5 0 00-3 0m-6-3V11m0-5.5v-1a1.5 1.5 0 013 0v1m0 0V11m0-5.5a1.5 1.5 0 013 0v3m0 0V11"></path></svg>
                        </button>
                        <div class="h-4 w-px bg-slate-300 mx-1"></div>
                        <button class="tool-btn p-1.5 rounded hover:bg-white hover:shadow text-slate-500" data-tool="line" title="直線">
                            <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M20 4L4 20"></path></svg>
                        </button>
                        <button class="tool-btn p-1.5 rounded hover:bg-white hover:shadow text-slate-500" data-tool="rect" title="矩形">
                            <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><rect x="3" y="3" width="18" height="18" rx="2" ry="2" stroke-width="2"></rect></svg>
                        </button>
                        <div class="h-4 w-px bg-slate-300 mx-1"></div>
                        <button id="btn-calibrate" class="tool-btn p-1.5 rounded hover:bg-white hover:shadow text-rose-500" title="スケール設定">
                            <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19.428 15.428a2 2 0 00-1.022-.547l-2.387-.477a6 6 0 00-3.86.517l-.318.158a6 6 0 01-3.86.517L6.05 15.21a2 2 0 00-1.806.547M8 4h8l-1 1v5.172a2 2 0 00.586 1.414l5 5c1.26 1.26.367 3.414-1.415 3.414H4.828c-1.782 0-2.674-2.154-1.414-3.414l5-5A2 2 0 009 10.172V5L8 4z"></path></svg>
                        </button>
                    </div>

                    <!-- Action Controls -->
                     <div class="flex items-center space-x-2">

                         <!-- Save Button -->
                         <button id="btn-save" class="flex items-center space-x-1 px-3 py-1.5 bg-emerald-600 text-white rounded hover:bg-emerald-700 shadow transition-colors">
                            <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M8 7H5a2 2 0 00-2 2v9a2 2 0 002 2h14a2 2 0 002-2V9a2 2 0 00-2-2h-3m-1 4l-3 3m0 0l-3-3m3 3V4"></path></svg>
                            <span class="text-sm font-bold">保存</span>
                        </button>
                        
                        <button id="btn-export-image" class="flex items-center space-x-1 px-3 py-1.5 bg-slate-600 text-white rounded hover:bg-slate-700 shadow transition-colors" title="現在の表示を画像として保存">
                            <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M4 16l4.586-4.586a2 2 0 012.828 0L16 16m-2-2l1.586-1.586a2 2 0 012.828 0L20 14m-6-6h.01M6 20h12a2 2 0 002-2V6a2 2 0 00-2-2H6a2 2 0 00-2 2v12a2 2 0 002 2z"></path></svg>
                            <span class="text-sm font-bold">出力</span>
                        </button>
                        
                        <div class="h-6 w-px bg-slate-200 mx-1"></div>

                        <button id="btn-zoom-out" class="p-1.5 hover:bg-slate-100 rounded" title="縮小"><svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M20 12H4"></path></svg></button>
                        <button id="btn-zoom-fit" class="px-2 py-1 text-xs font-bold hover:bg-slate-100 rounded" title="全体表示">FIT</button>
                        <button id="btn-zoom-in" class="p-1.5 hover:bg-slate-100 rounded" title="拡大"><svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M12 4v16m8-8H4"></path></svg></button>
                     </div>
                </div>

                <!-- Main Workspace (Split View) -->
            <div class="flex-1 relative flex overflow-hidden">
                
                <!-- Left: Source View (Original PDF) -->
                <div id="source-wrapper" class="w-1/2 bg-slate-800 border-r border-slate-700 relative flex flex-col">
                     <div class="bg-slate-900 text-slate-400 text-xs px-2 py-1 flex justify-between">
                        <span class="font-bold">Original Source (元図面)</span>
                        <span>View Only</span>
                     </div>
                     <div class="flex-1 overflow-auto flex items-center justify-center p-4">
                        <img id="source-image" src="" alt="Source" class="max-w-full shadow-lg hidden" />
                        <div id="source-placeholder" class="text-slate-600 text-center">
                            <i class="ph ph-file-pdf text-4xl mb-2"></i>
                            <p>No PDF Loaded</p>
                        </div>
                     </div>
                </div>

                <!-- Right: Edit View (Fabric Canvas) -->
                <div id="canvas-wrapper" class="w-1/2 relative bg-slate-100 overflow-hidden">
                    <canvas id="main-canvas"></canvas>
                    
                    <!-- Layer Control Panel -->
                    <div class="absolute top-4 right-4 bg-white rounded shadow-md border border-slate-200 p-2 z-10 opacity-90 hover:opacity-100 transition-opacity">
                        <h4 class="text-xs font-bold text-slate-500 mb-2 px-1">レイヤー表示</h4>
                        <div class="space-y-1">
                            <label class="flex items-center space-x-2 text-sm cursor-pointer hover:bg-slate-50 p-1 rounded">
                                <input type="checkbox" checked data-layer="column" class="layer-toggle text-indigo-600 rounded">
                                <span class="w-3 h-3 rounded-sm bg-red-100 border border-red-500 block"></span>
                                <span>柱 (Column)</span>
                            </label>
                            <label class="flex items-center space-x-2 text-sm cursor-pointer hover:bg-slate-50 p-1 rounded">
                                <input type="checkbox" checked data-layer="wall" class="layer-toggle text-indigo-600 rounded">
                                <span class="w-3 h-3 rounded-sm bg-green-100 border border-green-500 block"></span>
                                <span>壁 (Wall)</span>
                            </label>
                            <label class="flex items-center space-x-2 text-sm cursor-pointer hover:bg-slate-50 p-1 rounded">
                                <input type="checkbox" checked data-layer="beam" class="layer-toggle text-indigo-600 rounded">
                                <span class="w-3 h-3 rounded-sm bg-blue-100 border border-blue-500 block"></span>
                                <span>梁 (Beam)</span>
                            </label>
                            <label class="flex items-center space-x-2 text-sm cursor-pointer hover:bg-slate-50 p-1 rounded">
                                <input type="checkbox" checked data-layer="slab" class="layer-toggle text-indigo-600 rounded">
                                <span class="w-3 h-3 rounded-sm bg-yellow-100 border border-yellow-500 block"></span>
                                <span>床 (Slab)</span>
                            </label>
                            <div class="h-px bg-slate-100 my-1"></div>
                             <label class="flex items-center space-x-2 text-sm cursor-pointer hover:bg-slate-50 p-1 rounded">
                                <input type="checkbox" checked data-layer="text" class="layer-toggle text-indigo-600 rounded">
                                <span class="text-xs font-bold text-slate-500">T</span>
                                <span>文字 (Text)</span>
                            </label>
                        </div>
                    </div>

                    <!-- Loading Overlay for AI -->
                    <!-- Loading Overlay for AI -->
                    <div id="ai-loading" class="hidden absolute inset-0 bg-white/90 backdrop-blur-sm z-50 flex items-center justify-center flex-col">
                        <div class="w-64">
                            <h3 class="text-xl font-bold text-slate-800 mb-6 text-center">AI解析を実行中...</h3>
                            
                            <div class="space-y-4">
                                <!-- Step 1 -->
                                <div class="loading-step flex items-center gap-3 text-slate-400" id="step-1">
                                    <div class="step-icon w-6 h-6 rounded-full border-2 border-current flex items-center justify-center text-xs">1</div>
                                    <span class="font-medium">画像データの前処理</span>
                                </div>
                                <!-- Step 2 -->
                                <div class="loading-step flex items-center gap-3 text-slate-400" id="step-2">
                                    <div class="step-icon w-6 h-6 rounded-full border-2 border-current flex items-center justify-center text-xs">2</div>
                                    <span class="font-medium">Gemini Vision 解析</span>
                                </div>
                                <!-- Step 3 -->
                                <div class="loading-step flex items-center gap-3 text-slate-400" id="step-3">
                                    <div class="step-icon w-6 h-6 rounded-full border-2 border-current flex items-center justify-center text-xs">3</div>
                                    <span class="font-medium">ベクトル・積算データ生成</span>
                                </div>
                            </div>

                            <div class="mt-8 flex justify-center">
                                <div class="animate-spin rounded-full h-8 w-8 border-b-2 border-blue-600"></div>
                            </div>
                            <p class="text-xs text-slate-500 text-center mt-4">大規模な図面の場合、最大30秒ほどかかる場合があります</p>
                        </div>
                    </div>
                </div>
            </div>
        `;

        // 2. Initialize Controller
        // Wait for DOM
        requestAnimationFrame(async () => {
            this.controller = new CanvasController('main-canvas', 'canvas-wrapper');
            this.controller.init();

            // A. Try Load from Store FIRST (Memory cache logic)
            let loadedData = Store.get(s => s.canvasData);
            let hasMemoryData = loadedData && loadedData.pages && Object.keys(loadedData.pages).length > 0;

            // B. If no memory data, try Fetch from Server
            if (!hasMemoryData && currentProject) {
                try {
                    console.log("Loading data from server for project:", currentProject.id);
                    UIManager.showToast('クラウドからデータを読み込んでいます...', 'info');
                    const serverData = await EstimationService.loadCanvasData(currentProject.id);
                    if (serverData) {
                        loadedData = serverData;
                        // Update Store so other views can see it
                        Store.update(s => ({ canvasData: serverData }));
                        UIManager.showToast('データを復元しました', 'success');
                    } else {
                        console.log("No data found on server.");
                    }
                } catch (e) {
                    console.warn("Load failed or no file:", e);
                    // Just ignore if file not found
                }
            }

            // Apply Data
            if (loadedData && loadedData.calibration) {
                this.controller.state.pageData = loadedData.pages || {};
                this.controller.state.calibrationRatio = loadedData.calibration;
            }

            // [Persistence] Restore PDF from Store
            if (loadedData && loadedData.activePdfBuffer) {
                try {
                    console.log("[Persistence] Restoring PDF from memory...");
                    await this.controller.loadPDF(loadedData.activePdfBuffer);

                    // Render page (default to 1, or saved page if we add that later)
                    const lastPage = this.controller.state.currentPage || 1;
                    await this.controller.renderPage(lastPage);
                    this.updatePageInfo(); // This calls updateSourceView

                    const nav = document.getElementById('page-nav');
                    if (nav) nav.classList.remove('hidden');

                    UIManager.showToast('図面データをメモリから復元しました', 'info');
                } catch (e) {
                    console.error("PDF Restore Failed:", e);
                    UIManager.showToast('図面の復元に失敗しました', 'error');
                }
            } else if (Object.keys(loadedData?.pages || {}).length > 0) {
                UIManager.showToast('注: PDFデータが欠落しています（再アップロードが必要です）', 'warning');
            }

            this.bindEvents();
        });
    },

    currentPdfFile: null, // Store File Object

    bindEvents() {
        // PDF Upload
        const inpPdf = document.getElementById('inp-pdf');
        document.getElementById('btn-upload-pdf').onclick = () => inpPdf.click();

        inpPdf.onchange = async (e) => {
            const file = e.target.files[0];
            if (!file) return;

            this.currentPdfFile = file; // Save for AI

            try {
                // Auto-Create Project if undefined
                let currentProject = Store.get(s => s.currentProject);
                if (!currentProject) {
                    UIManager.showToast('仮プロジェクトを作成中...', 'info');
                    const tempName = file.name.replace(/\.pdf$/i, '') + ' (未保存)';

                    try {
                        const newProj = await ProjectService.create({
                            name: tempName,
                            description: 'PDFアップロードにより自動作成',
                            status: 'planning'
                        });
                        if (newProj) {
                            currentProject = newProj;
                            Store.update(s => ({ currentProject: newProj }));
                            this.updateProjectNameDisplay(newProj.name);
                            UIManager.showToast(`プロジェクト「${tempName}」を作成しました`, 'success');

                            // Reload project list in background to sync UI?
                            await Store.get(s => s.loadProjects?.());
                        }
                    } catch (pErr) {
                        console.error("Project Auto-Creation Failed:", pErr);
                        // Don't convert to fatal error, user might create manually later
                    }
                }

                UIManager.showToast('PDFを読み込んでいます...', 'info');
                const buffer = await file.arrayBuffer();

                // [Persistence] Save Buffer Global
                Store.update(s => ({
                    canvasData: {
                        ...s.canvasData,
                        activePdfBuffer: buffer,
                        activePdfName: file.name
                    }
                }));

                const info = await this.controller.loadPDF(buffer);

                this.updatePageInfo();
                document.getElementById('page-nav').classList.remove('hidden');

                UIManager.showToast('読み込み完了', 'success');

                // [Auto AI Analysis] Ask user if they want to start AI analysis
                const shouldAnalyze = confirm(
                    'PDFの読み込みが完了しました。\n\nAI解析を開始して、壁や柱を自動で拾い出しますか？\n\n（後で「再解析」ボタンからも実行できます）'
                );

                if (shouldAnalyze) {
                    // Trigger AI analysis automatically
                    setTimeout(() => {
                        document.getElementById('btn-ai-auto').click();
                    }, 500);
                }
            } catch (err) {
                console.error(err);
                UIManager.showToast('PDF読み込みエラー: ' + err.message, 'error');
            }
        };


        // AI Auto Estimation
        document.getElementById('btn-ai-auto').onclick = async () => {
            // 1. First ensure we have a file (PDF) to analyze
            if (!this.currentPdfFile) {
                UIManager.showToast('PDFを読み込んでください', 'warning');
                return;
            }

            // Show Loading & Init Step 1
            const loader = document.getElementById('ai-loading');
            loader.classList.remove('hidden');
            this.setLoadingStep(1);

            try {
                // Simulate Step 1 (Visual processing)
                await new Promise(r => setTimeout(r, 800));
                this.setLoadingStep(2); // Step 2: Gemini Vision

                const formData = new FormData();
                formData.append('file', this.currentPdfFile);
                formData.append('instruction', 'Identify all columns and walls');
                formData.append('page_number', this.controller.state.currentPage);

                // Inject Knowledge Base (Context-Aware)
                const specs = Store.get(s => s.projectSpecs);
                formData.append('project_knowledge', JSON.stringify(specs));

                UIManager.showToast('AIハイブリッド解析を実行中...', 'info');

                // Call Backend (New Hybrid Endpoint)
                const res = await fetch('http://localhost:8000/api/pdf-analysis/analyze-hybrid', {
                    method: 'POST',
                    body: formData
                });

                this.setLoadingStep(3); // Step 3: Vector Generation
                await new Promise(r => setTimeout(r, 600)); // Make sure user sees Step 3

                if (!res.ok) {
                    const err = await res.json().catch(() => ({}));
                    throw new Error(err.message || 'AI Analysis Failed');
                }

                const result = await res.json();
                console.log("[Hybrid AI Result]", result);

                // Hide Loader
                loader.classList.add('hidden');

                // DIRECT WORKFLOW (Phase 14): Bypass Validation Modal
                if (result.calculation && result.calculation.vectors) {
                    // 1. Direct Import
                    this.controller.importVectors(result.calculation.vectors);

                    UIManager.showToast(`AI解析完了: ${result.calculation.vectors.length}本の要素を検出しました`, 'success');
                } else {
                    UIManager.showToast('検出された要素はありませんでした', 'info');
                }

                // Update Source View
                this.updateSourceView();

            } catch (err) {
                console.error(err);
                loader.classList.add('hidden');

                // Detailed Error Handling for partial success
                if (err.message.includes('API')) {
                    alert(err.message + "\n\n一部の機能が制限されていますが、基本解析は完了している可能性があります。");
                } else {
                    UIManager.showToast('AI解析エラー: ' + err.message, 'error');
                }
            }
        };

        // Save Button
        document.getElementById('btn-save').onclick = async () => {
            const currentProject = Store.get(s => s.currentProject);
            if (!currentProject) {
                UIManager.showToast('プロジェクトが未選択のため保存できません', 'error');
                return;
            }

            // Sync current page buffer
            this.controller._savePageState(this.controller.state.currentPage);

            // Create Persistence Object
            const dataToSave = {
                pages: this.controller.state.pageData,
                calibration: this.controller.state.calibrationRatio,
                timestamp: Date.now()
            };

            try {
                UIManager.showToast('サーバーへ保存中...', 'info');
                await EstimationService.saveCanvasData(currentProject.id, dataToSave);
                UIManager.showToast('保存しました', 'success');

                // Update store too
                Store.update(s => ({ canvasData: dataToSave }));

            } catch (err) {
                console.error(err);
                UIManager.showToast('保存失敗: ' + err.message, 'error');
            }
        };

        // Export Image Button
        document.getElementById('btn-export-image').onclick = async () => {
            try {
                UIManager.showToast('画像生成中... (高解像度)', 'info');

                // Allow UI to update before sync heavy lifting
                await new Promise(r => setTimeout(r, 100));

                const dataUrl = this.controller.exportAsImage();
                if (!dataUrl) {
                    UIManager.showToast('画像の生成に失敗しました', 'error');
                    return;
                }

                // Create download link
                const link = document.createElement('a');
                link.download = `drawing_page_${this.controller.state.currentPage}_${Date.now()}.png`;
                link.href = dataUrl;
                document.body.appendChild(link);
                link.click();
                document.body.removeChild(link);

                UIManager.showToast('画像をダウンロードしました', 'success');
            } catch (e) {
                console.error(e);
                UIManager.showToast('出力エラー: ' + e.message, 'error');
            }
        };

        // Page Nav
        document.getElementById('btn-prev').onclick = async () => {
            if (!this.controller.pdfDoc) return;
            const current = this.controller.state.currentPage;
            if (current > 1) {
                await this.controller.renderPage(current - 1);
                this.updatePageInfo();
            }
        };

        document.getElementById('btn-next').onclick = async () => {
            if (!this.controller.pdfDoc) return;
            const current = this.controller.state.currentPage;
            if (current < this.controller.pdfDoc.numPages) {
                await this.controller.renderPage(current + 1);
                this.updatePageInfo();
            }
        };

        // Tools
        document.querySelectorAll('.tool-btn').forEach(btn => {
            btn.onclick = () => {
                const tool = btn.dataset.tool;
                this.controller.setTool(tool);
                this.updateToolUI(tool);
            };
        });

        // Zoom
        document.getElementById('btn-zoom-in').onclick = () => this.controller.zoom(1.1);
        document.getElementById('btn-zoom-out').onclick = () => this.controller.zoom(0.9);
        document.getElementById('btn-zoom-fit').onclick = () => this.controller.zoomToFit();

        // Calibration
        document.getElementById('btn-calibrate').onclick = () => {
            UIManager.showToast('スケール設定モード: 基準となる直線を引いてください', 'info');
            this.controller.startCalibration();
        };

        // Layer Control Events
        document.querySelectorAll('.layer-toggle').forEach(el => {
            el.onchange = (e) => {
                const layer = e.target.dataset.layer;
                const visible = e.target.checked;
                this.controller.toggleLayer(layer, visible);
            };
        });

        // Listen for internal Fabric events via Controller
        const canvas = this.controller.fabricCanvas;
        if (canvas) {
            canvas.on('selection:created', (e) => this.showMeasurement(e.selected[0]));
            canvas.on('selection:updated', (e) => this.showMeasurement(e.selected[0]));
            canvas.on('selection:cleared', () => this.showMeasurement(null));

            // Custom event when drawing finishes
            canvas.on('object:added', (e) => {
                if (this.controller.state.isCalibrating && e.target.type === 'line') {
                    // Line drawn for calibration
                    this.handleCalibrationInput(e.target);
                }
            });
        }
    },

    showValidationModal(result) {
        console.log("[CanvasView] Opening Validation Modal", result);
        const modalId = 'ai-validation-modal';
        let modal = document.getElementById(modalId);

        // Remove existing to ensure fresh state
        if (modal) modal.remove();

        // Safety check for preview image
        const imgSrc = result.preview_image
            ? `data:image/png;base64,${result.preview_image}`
            : 'data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHdpZHRoPSIxMDAiIGhlaWdodD0iMTAwIj48cmVjdCB3aWR0aD0iMTAwJSIgaGVpZ2h0PSIxMDAlIiBmaWxsPSIjMzMzIi8+PHRleHQgeD0iNTAlIiB5PSI1MCUiIGRvbWluYW50LWJhc2VsaW5lPSJtaWRkbGUiIHRleHQtYW5jaG9yPSJtaWRkbGUiIGZpbGw9IiNmZmYiPk5vIFByZXZpZXc8L3RleHQ+PC9zdmc+';

        const html = `
        <div id="${modalId}" class="ai-validation-modal active">
            <div class="ai-validation-content">
                <div class="ai-validation-header">
                    <div class="flex items-center space-x-3">
                        <div class="bg-indigo-600 p-1.5 rounded text-white">
                           <svg class="w-5 h-5" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M19.428 15.428a2 2 0 00-1.022-.547l-2.387-.477a6 6 0 00-3.86.517l-.318.158a6 6 0 01-3.86.517L6.05 15.21a2 2 0 00-1.806.547M8 4h8l-1 1v5.172a2 2 0 00.586 1.414l5 5c1.26 1.26.367 3.414-1.415 3.414H4.828c-1.782 0-2.674-2.154-1.414-3.414l5-5A2 2 0 009 10.172V5L8 4z"></path></svg>
                        </div>
                        <div>
                            <h3 class="font-bold text-lg">AI解析結果の検証</h3>
                            <p class="text-xs text-slate-400">Target Layer: ${result.semantic_info?.target_layer || 'Auto'} | Scale: 1:${result.semantic_info?.scale_ratio || '?'}</p>
                        </div>
                    </div>
                    <button class="text-slate-400 hover:text-white" onclick="document.getElementById('${modalId}').remove()">
                        <svg class="w-6 h-6" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M6 18L18 6M6 6l12 12"></path></svg>
                    </button>
                </div>
                
                <div class="ai-validation-body">
                    <!-- Left: Source -->
                    <div class="ai-pane bg-slate-900 flex items-center justify-center p-4">
                        <div class="relative w-full h-full flex flex-col">
                            <div class="absolute top-2 left-2 bg-black/50 text-white px-2 py-1 rounded text-xs z-10">Original Source</div>
                             <img src="${imgSrc}" class="max-w-full max-h-full object-contain mx-auto shadow-lg border border-slate-700" />
                        </div>
                    </div>
                    
                    <!-- Right: AI Result -->
                    <div class="ai-pane bg-slate-800 flex flex-col">
                         <div class="ai-pane-header flex justify-between items-center">
                            <span>Detected Vectors (${result.calculation.vectors.length})</span>
                            <span class="text-xs text-green-400">● Live Preview</span>
                         </div>
                         <div class="ai-pane-content relative w-full h-full bg-[#e5e5e5]" id="validation-canvas-wrapper">
                             <canvas id="validation-canvas"></canvas>
                         </div>
                    </div>
                </div>
                
                <div class="ai-validation-footer">
                    <button class="px-4 py-2 rounded text-slate-300 hover:text-white transition-colors font-medium hover:bg-white/5" onclick="document.getElementById('${modalId}').remove()">
                        破棄 (Discard)
                    </button>
                    <button id="btn-approve-ai" class="px-6 py-2 bg-indigo-600 hover:bg-indigo-700 text-white rounded font-bold shadow-lg transition-all flex items-center space-x-2 border border-indigo-500">
                        <svg class="w-4 h-4" fill="none" stroke="currentColor" viewBox="0 0 24 24"><path stroke-linecap="round" stroke-linejoin="round" stroke-width="2" d="M5 13l4 4L19 7"></path></svg>
                        <span>承認して取り込む (Approve)</span>
                    </button>
                </div>
            </div>
        </div>
        `;

        document.body.insertAdjacentHTML('beforeend', html);

        // Initialize Validation Preview Canvas
        // We use a temporary Fabric canvas to render the vectors
        // Logic similar to importVectors but for display only
        requestAnimationFrame(() => {
            const wrapper = document.getElementById('validation-canvas-wrapper');
            const canEl = document.getElementById('validation-canvas');
            canEl.width = wrapper.clientWidth;
            canEl.height = wrapper.clientHeight;

            // Simple 2D Context for preview is lighter than Fabric, 
            // but we want to show exactly what will be imported.
            // Let's use basic 2D drawing for speed and robustness in this preview.
            const ctx = canEl.getContext('2d');

            // 1. Calculate Bounds
            // 1. Calculate Bounds (Start fresh)
            const vectors = result.calculation.vectors;
            let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
            let hasGeometry = false;

            vectors.forEach(v => {
                if (v.type === 'line') {
                    minX = Math.min(minX, v.x1, v.x2);
                    minY = Math.min(minY, v.y1, v.y2);
                    maxX = Math.max(maxX, v.x1, v.x2);
                    maxY = Math.max(maxY, v.y1, v.y2);
                    hasGeometry = true;
                } else if (v.type === 'text') {
                    // Consider text position for bounds
                    minX = Math.min(minX, v.x);
                    minY = Math.min(minY, v.y);
                    maxX = Math.max(maxX, v.x + (v.width || 10)); // Estimate width if missing
                    maxY = Math.max(maxY, v.y + (v.fontSize || 10));
                    hasGeometry = true;
                }
            });



            // Handle Empty or Invalid Bounds
            if (vectors.length === 0 || !hasGeometry || minX === Infinity) {
                ctx.clearRect(0, 0, canEl.width, canEl.height);
                ctx.fillStyle = '#f3f4f6'; // Gray-100 bg
                ctx.fillRect(0, 0, canEl.width, canEl.height);

                ctx.font = 'bold 16px sans-serif';
                ctx.fillStyle = '#ef4444'; // Red-500
                ctx.textAlign = 'center';
                ctx.textBaseline = 'middle';
                ctx.fillText('解析対象が見つかりませんでした (No Geometry)', canEl.width / 2, canEl.height / 2);
                return;
            }

            const contentW = maxX - minX;
            const contentH = maxY - minY;

            // Avoid division by zero
            if (contentW <= 0.1) minX -= 50, maxX += 50;
            if (contentH <= 0.1) minY -= 50, maxY += 50;

            const safeW = Math.max(maxX - minX, 100);
            const safeH = Math.max(maxY - minY, 100);

            // 2. Scale to Fit Canvas (Robust)
            const padding = 40;
            const scaleX = (canEl.width - padding) / safeW;
            const scaleY = (canEl.height - padding) / safeH;
            const scale = Math.min(scaleX, scaleY);

            const offsetX = (canEl.width - safeW * scale) / 2 - minX * scale;
            const offsetY = (canEl.height - safeH * scale) / 2 - minY * scale;

            // 3. Draw High Contrast
            ctx.clearRect(0, 0, canEl.width, canEl.height);
            ctx.fillStyle = '#ffffff'; // White bg
            ctx.fillRect(0, 0, canEl.width, canEl.height);

            ctx.lineCap = 'round';
            ctx.lineJoin = 'round';

            vectors.forEach(v => {
                if (v.type === 'line') {
                    const x1 = v.x1 * scale + offsetX;
                    const y1 = v.y1 * scale + offsetY;
                    const x2 = v.x2 * scale + offsetX;
                    const y2 = v.y2 * scale + offsetY;

                    // Draw Line
                    ctx.strokeStyle = '#dc2626'; // Red-600
                    ctx.lineWidth = 3;
                    ctx.beginPath();
                    ctx.moveTo(x1, y1);
                    ctx.lineTo(x2, y2);
                    ctx.stroke();

                    // Draw Endpoint Dots (to see connectivity)
                    ctx.fillStyle = '#1d4ed8'; // Blue-700
                    ctx.beginPath();
                    ctx.arc(x1, y1, 3, 0, Math.PI * 2);
                    ctx.arc(x2, y2, 3, 0, Math.PI * 2);
                    ctx.fill();

                } else if (v.type === 'text') {
                    const tx = v.x * scale + offsetX;
                    const ty = v.y * scale + offsetY;
                    const fontSize = Math.max(10, (v.fontSize || 12) * scale);

                    ctx.font = `bold ${fontSize}px sans-serif`;
                    ctx.fillStyle = '#7e22ce'; // Purple-700
                    ctx.textAlign = 'left';
                    ctx.fillText(v.text, tx, ty + fontSize);
                }
            });

            // Bind Approve Action
            document.getElementById('btn-approve-ai').onclick = () => {
                // remove modal
                document.getElementById(modalId).remove();

                // Import into Main Controller
                this.controller.importVectors(vectors);
                UIManager.showToast('AIデータをキャンバスに取り込みました', 'success');
            };
        });
    },

    async handleCalibrationInput(lineObj) {
        // Calculate pixel length
        const dx = lineObj.x2 - lineObj.x1;
        const dy = lineObj.y2 - lineObj.y1;
        const pxLen = Math.sqrt(dx * dx + dy * dy);

        // Prompt User
        const input = prompt("この線の実際の長さ(メートル)を入力してください", "3.0");

        if (input !== null) {
            const meters = parseFloat(input);
            if (!isNaN(meters) && meters > 0) {
                this.controller.setCalibration(pxLen, meters);
                UIManager.showToast(`スケール設定完了: ${meters}m`, 'success');
            } else {
                UIManager.showToast("無効な数値です", 'error');
            }
        }

        // Cleanup calibration line
        this.controller.fabricCanvas.remove(lineObj);
        this.controller.setTool('select');
    },

    showMeasurement(obj) {
        const statusBar = document.getElementById('status-bar');
        if (!statusBar) return;

        if (!obj) {
            statusBar.innerHTML = '';
            this.hidePropertyEditor();
            return;
        }

        const m = this.controller.getMeasurement(obj);

        // Show Prop Editor
        this.showPropertyEditor(obj, m);

        if (m) {
            statusBar.innerHTML = `
                <span class="font-mono bg-slate-800 text-white px-2 py-1 rounded text-xs mr-2">
                    ${m.label} (${m.category})
                </span>
                <span class="font-mono bg-emerald-600 text-white px-2 py-1 rounded text-xs">
                    ${m.value.toFixed(3)} ${m.unit}
                </span>
            `;
        } else {
            if (this.controller.state.calibrationRatio === null) {
                statusBar.innerHTML = `<span class="text-rose-500 text-xs">⚠ スケール未設定</span>`;
            }
        }
    },

    showPropertyEditor(obj, measurement) {
        let panel = document.getElementById('prop-panel');
        if (!panel) {
            panel = document.createElement('div');
            panel.id = 'prop-panel';
            panel.className = 'absolute top-16 right-4 w-72 bg-white rounded-lg shadow-xl border border-slate-200 p-4 animate-fadeIn z-20';
            panel.innerHTML = `
                <h3 class="text-sm font-bold text-slate-700 mb-3">プロパティ編集</h3>
                <div class="space-y-3">
                    <div>
                        <label class="block text-xs font-medium text-slate-500 mb-1">名称 (Label)</label>
                        <input type="text" id="prop-label" class="w-full text-sm px-2 py-1 border rounded focus:ring-2 focus:ring-blue-500 outline-none">
                    </div>
                    <div>
                        <label class="block text-xs font-medium text-slate-500 mb-1">種別 (Category)</label>
                        <select id="prop-category" class="w-full text-sm px-2 py-1 border rounded focus:ring-2 focus:ring-blue-500 outline-none">
                            <option value="general">一般</option>
                            <option value="wall">壁 (Wall)</option>
                            <option value="column">柱 (Column)</option>
                            <option value="beam">梁 (Beam)</option>
                            <option value="slab">床 (Slab)</option>
                        </select>
                    </div>
                     <div>
                        <label class="block text-xs font-medium text-slate-500 mb-1">使用材料 (Material)</label>
                        <select id="prop-material" class="w-full text-sm px-2 py-1 border rounded focus:ring-2 focus:ring-blue-500 outline-none">
                            <option value="">(自動/未指定)</option>
                            <!-- Dynamically populated -->
                        </select>
                    </div>
                     <div>
                        <label class="block text-xs font-medium text-slate-500 mb-1">色 (Color)</label>
                        <div class="flex space-x-2">
                            <button class="w-6 h-6 rounded-full bg-red-500 hover:ring-2 ring-offset-1 ring-red-300" data-color="red"></button>
                            <button class="w-6 h-6 rounded-full bg-blue-500 hover:ring-2 ring-offset-1 ring-blue-300" data-color="blue"></button>
                            <button class="w-6 h-6 rounded-full bg-green-500 hover:ring-2 ring-offset-1 ring-green-300" data-color="green"></button>
                             <button class="w-6 h-6 rounded-full bg-orange-500 hover:ring-2 ring-offset-1 ring-orange-300" data-color="orange"></button>
                        </div>
                    </div>
                </div>
            `;
            document.getElementById('canvas-wrapper').appendChild(panel);

            // Events
            panel.querySelector('#prop-label').oninput = (e) => {
                this.controller.updateActiveObject({ label: e.target.value });
            };
            panel.querySelector('#prop-category').onchange = (e) => {
                this.controller.updateActiveObject({ category: e.target.value });
            };
            panel.querySelector('#prop-material').onchange = (e) => {
                this.controller.updateActiveObject({ materialId: e.target.value }); // Bind material ID
            };
            panel.querySelectorAll('[data-color]').forEach(btn => {
                btn.onclick = () => {
                    this.controller.updateActiveObject({ color: btn.dataset.color });
                };
            });
        }

        panel.style.display = 'block';

        // Populate Data
        const labelInp = panel.querySelector('#prop-label');
        const catSel = panel.querySelector('#prop-category');
        const matSel = panel.querySelector('#prop-material');

        if (labelInp) labelInp.value = obj.label || '';
        if (catSel) catSel.value = obj.category || 'general';

        // Populate Materials based on Store
        const materials = Store.get(s => s.masterData.materials) || [];

        // Build Options
        let matOptions = '<option value="">(自動/未指定)</option>';
        materials.forEach(m => {
            // Optional optimization: filter by category match?
            // For now, list all to allow flexibility.
            matOptions += `<option value="${m.id}">${m.name} (¥${m.unit_price})</option>`;
        });

        if (matSel) {
            matSel.innerHTML = matOptions;
            matSel.value = obj.materialId || '';
        }
    },

    hidePropertyEditor() {
        const panel = document.getElementById('prop-panel');
        if (panel) panel.style.display = 'none';
    },

    updateToolUI(activeTool) {
        document.querySelectorAll('.tool-btn').forEach(btn => {
            if (btn.dataset.tool === activeTool) {
                btn.classList.add('bg-white', 'shadow', 'text-blue-600');
                btn.classList.remove('text-slate-500', 'hover:bg-white', 'hover:shadow');
            } else {
                btn.classList.remove('bg-white', 'shadow', 'text-blue-600');
                btn.classList.add('text-slate-500', 'hover:bg-white', 'hover:shadow');
            }
        });
    },

    updateProjectNameDisplay(projectName) {
        const el = document.getElementById('project-name-text');
        if (el && projectName) {
            el.textContent = projectName;
        }
    },

    updatePageInfo() {
        const state = this.controller.state;
        const el = document.getElementById('page-info');
        if (el) {
            el.textContent = `Page ${state.currentPage} / ${state.totalPages}`;
        }

        // Also update Page Tabs
        this.renderPageTabs();

        // Update Source View
        this.updateSourceView();
    },

    renderPageTabs() {
        const nav = document.getElementById('page-nav-bar');
        if (!nav) return;

        const state = this.controller.state;
        const total = state.totalPages;
        const current = state.currentPage;

        // Clear
        nav.innerHTML = '';

        for (let i = 1; i <= total; i++) {
            const btn = document.createElement('button');
            const isActive = i === current;

            btn.className = `px-3 py-1 text-xs font-medium rounded transition-colors whitespace-nowrap flex items-center gap-1 ${isActive
                ? 'bg-blue-600 text-white shadow'
                : 'bg-white text-slate-600 hover:bg-slate-50 border border-slate-200'
                }`;

            btn.innerHTML = `<i class="ph ph-file"></i> Page ${i}`;

            btn.onclick = async () => {
                if (i !== current) {
                    await this.controller.renderPage(i);
                    this.updatePageInfo();
                }
            };

            nav.appendChild(btn);
        }
    },

    updateSourceView() {
        if (!this.controller) return;

        // Defensive: Check if method exists (Cache busting failsafe)
        let imgUrl = null;
        if (typeof this.controller.getCurrentPageImage === 'function') {
            imgUrl = this.controller.getCurrentPageImage();
        } else {
            // Fallback for cached stale controller
            console.warn("[CanvasView] Using fallback for getCurrentPageImage (Stale Code Detect)");
            const bg = this.controller.fabricCanvas?.backgroundImage;
            if (bg) {
                if (bg instanceof HTMLImageElement) imgUrl = bg.src;
                else if (bg.toDataURL) imgUrl = bg.toDataURL();
            }
        }

        const imgEl = document.getElementById('source-image');
        const placeholder = document.getElementById('source-placeholder');

        if (imgUrl && imgEl) {
            imgEl.src = imgUrl;
            imgEl.classList.remove('hidden');
            if (placeholder) placeholder.classList.add('hidden');
        } else {
            if (imgEl) imgEl.classList.add('hidden');
            if (placeholder) placeholder.classList.remove('hidden');
        }
    },

    unmount() {
        console.log("[CanvasView] Unmounting...");
        if (this.controller) {
            // Save Memory State too (for view switching)
            this.controller._savePageState(this.controller.state.currentPage);
            Store.update(state => ({
                canvasData: {
                    pages: this.controller.state.pageData,
                    calibration: this.controller.state.calibrationRatio
                }
            }));

            this.controller.destroy();
            this.controller = null;
        }
    },

    // AI Progress UI Helper
    setLoadingStep(step) {
        // Reset all
        [1, 2, 3].forEach(i => {
            const el = document.getElementById(`step-${i}`);
            if (!el) return;

            if (i < step) {
                // Done
                el.className = 'loading-step flex items-center gap-3 text-blue-600';
                el.querySelector('.step-icon').innerHTML = '<i class="ph ph-check"></i>';
                el.querySelector('.step-icon').className = 'step-icon w-6 h-6 rounded-full bg-blue-100 border-2 border-blue-600 flex items-center justify-center text-xs';
            } else if (i === step) {
                // Active
                el.className = 'loading-step flex items-center gap-3 text-blue-800 font-bold';
                el.querySelector('.step-icon').innerHTML = i;
                el.querySelector('.step-icon').className = 'step-icon w-6 h-6 rounded-full border-2 border-blue-600 flex items-center justify-center text-xs animate-pulse';
            } else {
                // Pending
                el.className = 'loading-step flex items-center gap-3 text-slate-400';
                el.querySelector('.step-icon').innerHTML = i;
                el.querySelector('.step-icon').className = 'step-icon w-6 h-6 rounded-full border-2 border-current flex items-center justify-center text-xs';
            }
        });
    },

    init(controller) {
        this.controller = controller;
        this.bindEvents();
        this.renderSpecIndicator(); // Init Spec IO
    },

    // [Phase 12] Spec Board UI
    renderSpecIndicator() {
        const specs = Store.get(s => s.projectSpecs);
        let container = document.getElementById('spec-indicator-container');

        // Create container if missing (insert into toolbar)
        if (!container) {
            const toolbar = document.querySelector('.toolbar-left');
            if (toolbar) {
                container = document.createElement('div');
                container.id = 'spec-indicator-container';
                container.className = 'flex items-center gap-2 ml-4 px-3 py-1 bg-slate-100 rounded cursor-pointer hover:bg-slate-200 transition-colors border border-slate-300';
                container.title = '仕様書・仕上げ情報 (クリックで編集)';
                container.onclick = () => this.showSpecEditor();
                toolbar.appendChild(container); // Append to toolbar
            }
        }

        if (!container) return;

        // Content
        const fc = specs.concrete_strength?.[0] || 'FC未設定';
        const finishes = specs.finishes?.length || 0;

        container.innerHTML = `
            <span class="text-xs font-bold text-slate-600">SPEC:</span>
            <span class="text-sm font-medium text-blue-700">${fc}</span>
            <span class="text-xs text-slate-500">| 仕上げ: ${finishes}種</span>
            <i class="ph ph-pencil-simple text-slate-400 text-xs ml-1"></i>
        `;
    },

    showSpecEditor() {
        const specs = Store.get(s => s.projectSpecs);
        const finishes = specs.finishes || [];

        const overlay = document.createElement('div');
        overlay.className = 'fixed inset-0 bg-black/50 z-50 flex items-center justify-center';

        // Generate Rows HTML
        const rowsHtml = finishes.map((f, i) => `
            <tr class="border-b" data-index="${i}">
                <td class="p-2"><input type="text" class="inp-area w-full border rounded px-2 py-1 text-sm" value="${f.area}" placeholder="場所 (例: 外壁)"></td>
                <td class="p-2"><input type="text" class="inp-type w-full border rounded px-2 py-1 text-sm" value="${f.type}" placeholder="仕上げ (例: タイル)"></td>
                <td class="p-2 text-center">
                    <button class="btn-delete-row text-red-500 hover:text-red-700">
                        <i class="ph ph-trash"></i>
                    </button>
                </td>
            </tr>
        `).join('');

        overlay.innerHTML = `
            <div class="bg-white rounded-lg shadow-xl p-6 w-[600px] max-h-[80vh] flex flex-col">
                <div class="flex items-center justify-between mb-4">
                    <h3 class="text-lg font-bold flex items-center gap-2">
                        <i class="ph ph-clipboard-text"></i> プロジェクト仕様書 (Spec Board)
                    </h3>
                    <div class="text-xs text-slate-500">AI解析や手入力で仕様を管理</div>
                </div>
                
                <div class="space-y-4 overflow-y-auto flex-1 pr-2">
                    <div>
                        <label class="block text-sm font-medium text-slate-700 mb-1">コンクリート強度 (FC)</label>
                        <input type="text" id="inp-spec-fc" class="w-full border rounded px-3 py-2" 
                               value="${(specs.concrete_strength || []).join(', ')}" 
                               placeholder="例: FC21, FC27">
                        <p class="text-xs text-slate-500 mt-1">カンマ区切りで複数入力可</p>
                    </div>
                    
                    <div>
                        <label class="block text-sm font-medium text-slate-700 mb-1">仕上げリスト</label>
                        <div class="border rounded overflow-hidden">
                            <table class="w-full text-left border-collapse">
                                <thead class="bg-slate-50 text-xs text-slate-600 uppercase">
                                    <tr>
                                        <th class="p-2 w-1/2">施工箇所 (Area)</th>
                                        <th class="p-2 w-1/2">仕上げ (Type)</th>
                                        <th class="p-2 w-10"></th>
                                    </tr>
                                </thead>
                                <tbody id="spec-table-body">
                                    ${rowsHtml}
                                </tbody>
                            </table>
                        </div>
                        <button id="btn-add-row" class="mt-2 text-sm text-blue-600 hover:text-blue-800 flex items-center gap-1">
                            <i class="ph ph-plus-circle"></i> 行を追加
                        </button>
                    </div>

                    <div>
                        <label class="block text-sm font-medium text-slate-700 mb-1">AI解析メモ / 警告</label>
                        <div class="bg-slate-50 p-2 rounded text-xs text-red-600 max-h-20 overflow-y-auto border">
                            ${specs.warning || specs.error || '特になし'}
                        </div>
                    </div>
                </div>

                <div class="mt-6 flex justify-end gap-2 pt-4 border-t">
                    <button id="btn-spec-close" class="px-4 py-2 text-slate-600 hover:bg-slate-100 rounded">キャンセル</button>
                    <button id="btn-spec-save" class="px-4 py-2 bg-blue-600 text-white rounded hover:bg-blue-700 shadow-sm">保存して適用</button>
                </div>
            </div>
        `;

        document.body.appendChild(overlay);

        const tbody = overlay.querySelector('#spec-table-body');

        // Add Row Handler
        overlay.querySelector('#btn-add-row').onclick = () => {
            const tr = document.createElement('tr');
            tr.className = 'border-b';
            tr.innerHTML = `
                <td class="p-2"><input type="text" class="inp-area w-full border rounded px-2 py-1 text-sm" placeholder="場所"></td>
                <td class="p-2"><input type="text" class="inp-type w-full border rounded px-2 py-1 text-sm" placeholder="仕上げ"></td>
                <td class="p-2 text-center">
                    <button class="btn-delete-row text-red-500 hover:text-red-700"><i class="ph ph-trash"></i></button>
                </td>
            `;
            tbody.appendChild(tr);
        };

        // Delete Row Handler (Event Delegation)
        tbody.onclick = (e) => {
            const btn = e.target.closest('.btn-delete-row');
            if (btn) {
                btn.closest('tr').remove();
            }
        };

        // Close Handler
        overlay.querySelector('#btn-spec-close').onclick = () => overlay.remove();

        // Save Handler
        overlay.querySelector('#btn-spec-save').onclick = () => {
            const rawFc = overlay.querySelector('#inp-spec-fc').value;

            try {
                const newFc = rawFc.split(',').map(s => s.trim()).filter(Boolean);

                // Scrape Table
                const newFinishes = [];
                tbody.querySelectorAll('tr').forEach(tr => {
                    const area = tr.querySelector('.inp-area').value.trim();
                    const type = tr.querySelector('.inp-type').value.trim();
                    if (area && type) {
                        newFinishes.push({ area, type });
                    }
                });

                Store.update(s => ({
                    projectSpecs: {
                        ...s.projectSpecs,
                        concrete_strength: newFc,
                        finishes: newFinishes
                    }
                }));
                this.renderSpecIndicator();
                overlay.remove();
                UIManager.showToast('仕様書情報を更新しました', 'success');
            } catch (e) {
                alert('保存中にエラーが発生しました: ' + e.message);
            }
        };
    },

    unmount() {
        console.log("[CanvasView] Unmounting...");
        if (this.controller) {
            // Force Save Current Page State
            if (this.controller.state.currentPage) {
                this.controller._savePageState(this.controller.state.currentPage);
            }

            // Persist to Store
            Store.update(s => ({
                canvasData: {
                    ...s.canvasData,
                    pages: this.controller.state.pageData,
                    calibration: this.controller.state.calibrationRatio
                    // activePdfBuffer is already there
                }
            }));

            this.controller.destroy();
            this.controller = null;
        }
    }
};
