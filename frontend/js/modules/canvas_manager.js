
import { state } from './state.js';
import * as UI from './ui.js';

// Global Fabric instance
let canvas = null;

export const CanvasManager = {
    pdfDoc: null,
    pageNum: 1,
    pageStates: {},

    init() {
        console.log("CanvasManager: Initializing...");

        // Config PDF.js Worker
        if (window.pdfjsLib) {
            window.pdfjsLib.GlobalWorkerOptions.workerSrc = 'https://cdnjs.cloudflare.com/ajax/libs/pdf.js/2.16.105/pdf.worker.min.js';
        }

        // Guard: Prevent double initialization
        if (canvas) {
            console.log("CanvasManager: Already initialized");
            this.resizeCanvas();
            return;
        }

        if (!window.fabric) {
            console.error("Fabric.js not loaded!");
            return;
        }

        const canvasEl = document.getElementById('takeoff-canvas');
        if (!canvasEl) return;

        // Initialize Fabric Canvas
        const wrapper = document.querySelector('.takeoff-canvas-wrapper');
        canvas = new fabric.Canvas('takeoff-canvas', {
            width: wrapper.clientWidth,
            height: wrapper.clientHeight,
            backgroundColor: '#fff',
            selection: true
        });

        // Resize Listener
        window.addEventListener('resize', () => this.resizeCanvas());

        console.log("CanvasManager: Fabric Canvas created", canvas);
        this.setupEventListeners();
    },

    resizeCanvas() {
        if (!canvas) return;
        const wrapper = document.querySelector('.takeoff-canvas-wrapper');
        if (wrapper) {
            canvas.setDimensions({
                width: wrapper.clientWidth,
                height: wrapper.clientHeight
            });
            canvas.renderAll();
        }
    },

    setupEventListeners() {
        if (!canvas) return;

        // Mouse Wheel Zoom
        canvas.on('mouse:wheel', function (opt) {
            var delta = opt.e.deltaY;
            var zoom = canvas.getZoom();
            // zoom *= 0.999 ** delta; // Using Math.pow for safety
            zoom *= Math.pow(0.999, delta);
            if (zoom > 20) zoom = 20;
            if (zoom < 0.01) zoom = 0.01;

            // Zoom to point
            canvas.zoomToPoint({ x: opt.e.offsetX, y: opt.e.offsetY }, zoom);
            opt.e.preventDefault();
            opt.e.stopPropagation();
        });

        // PDF Upload Listener
        const pdfInput = document.getElementById('takeoff-pdf-input');
        const pdfBtn = document.getElementById('takeoff-pdf-btn');
        const prevBtn = document.getElementById('pdf-prev-btn');
        const nextBtn = document.getElementById('pdf-next-btn');

        if (pdfBtn && pdfInput) {
            if (!pdfBtn.dataset.bound) {
                pdfBtn.addEventListener('click', () => pdfInput.click());
                pdfBtn.dataset.bound = "true";
            }
        }

        if (pdfInput) {
            pdfInput.onchange = (e) => this.handlePDFUpload(e);
        }

        // Nav Buttons
        if (prevBtn) {
            prevBtn.onclick = () => this.changePage(-1);
        }
        if (nextBtn) {
            nextBtn.onclick = () => this.changePage(1);
        }
    },

    async handlePDFUpload(e) {
        const file = e.target.files[0];
        if (!file || file.type !== 'application/pdf') {
            UI.showToast('PDFファイルを選択してください', 'error');
            return;
        }

        UI.showToast('PDFを読み込んでいます...');

        try {
            const arrayBuffer = await file.arrayBuffer();
            this.pdfDoc = await pdfjsLib.getDocument(arrayBuffer).promise;

            // Trigger Page List Generation
            this.renderPageList();

            // Show Nav
            const nav = document.getElementById('pdf-nav-controls');
            if (nav) nav.style.display = 'flex';

            this.pageNum = 1;
            await this.renderPage(this.pageNum);

            UI.showToast('図面をロードしました');

        } catch (error) {
            console.error('PDF Load Error:', error);
            UI.showToast('PDFの読み込みに失敗しました', 'error');
        }
    },

    renderPageList() {
        const listContainer = document.getElementById('pdf-page-list');
        const outerContainer = document.getElementById('pdf-page-list-container');
        if (!listContainer || !outerContainer) return;

        outerContainer.style.display = 'block';
        listContainer.innerHTML = '';

        for (let i = 1; i <= this.pdfDoc.numPages; i++) {
            const btn = document.createElement('div');
            btn.className = 'pdf-page-item';
            btn.style.padding = '5px 10px';
            btn.style.cursor = 'pointer';
            btn.style.borderBottom = '1px solid #eee';
            btn.style.fontSize = '0.9rem';
            btn.textContent = `Page ${i}`;
            btn.dataset.page = i;

            if (i === this.pageNum) btn.style.background = '#e2e8f0';

            btn.onclick = () => this.changePage(i - this.pageNum);

            listContainer.appendChild(btn);
        }
    },

    updatePageListHighlight() {
        const listContainer = document.getElementById('pdf-page-list');
        if (!listContainer) return;

        Array.from(listContainer.children).forEach(child => {
            if (parseInt(child.dataset.page) === this.pageNum) {
                child.style.background = '#e2e8f0';
                child.style.fontWeight = 'bold';
            } else {
                child.style.background = 'white';
                child.style.fontWeight = 'normal';
            }
        });
    },

    saveCurrentPageState() {
        if (!canvas || !this.pageNum) return;
        const json = canvas.toJSON(['id', 'elementId', 'customProps']);

        this.pageStates[this.pageNum] = {
            objects: json.objects,
            viewportTransform: canvas.viewportTransform
        };
        console.log(`Saved state for Page ${this.pageNum}`, this.pageStates[this.pageNum]);
    },

    async restorePageState(pageNum) {
        if (!canvas) return;

        // canvas.remove(...canvas.getObjects()); // Spread operator might be issue?
        // Safe alternative:
        const currentObjects = canvas.getObjects();
        // Create a copy array to avoid mutation issues during iteration removal if needed, but remove() handles it.
        // Actually, remove takes varargs. apply is safe.
        // Or simply: canvas.clear(); but that removes background.
        // safer:
        canvas.remove.apply(canvas, currentObjects);

        const state = this.pageStates[pageNum];
        if (state && state.objects) {
            fabric.util.enlivenObjects(state.objects, (objs) => {
                objs.forEach((o) => {
                    canvas.add(o);
                });
                canvas.renderAll();
            });

            if (state.viewportTransform) {
                canvas.setViewportTransform(state.viewportTransform);
            }
        } else {
            canvas.setZoom(1);
            canvas.absolutePan({ x: 0, y: 0 });
        }
    },

    async changePage(offset) {
        if (!this.pdfDoc) return;
        const newPage = this.pageNum + offset;

        if (newPage >= 1 && newPage <= this.pdfDoc.numPages && newPage !== this.pageNum) {

            this.saveCurrentPageState();

            this.pageNum = newPage;

            await this.renderPage(this.pageNum);

            await this.restorePageState(this.pageNum);

            this.updatePageListHighlight();
        }
    },

    async renderPage(num) {
        if (!this.pdfDoc) return;

        try {
            const page = await this.pdfDoc.getPage(num);
            const viewport = page.getViewport({ scale: 2.0 });
            const tempCanvas = document.createElement('canvas');
            const context = tempCanvas.getContext('2d');
            tempCanvas.height = viewport.height;
            tempCanvas.width = viewport.width;

            await page.render({
                canvasContext: context,
                viewport: viewport
            }).promise;

            const dataUrl = tempCanvas.toDataURL('image/png');
            await this.loadPDF(dataUrl);

            const display = document.getElementById('pdf-page-display');
            if (display) {
                display.textContent = `${num} / ${this.pdfDoc.numPages}`;
            }

        } catch (e) {
            console.error('Render Page Error', e);
        }
    },

    loadPDF(pdfDataUrl) {
        return new Promise((resolve) => {
            if (!canvas) {
                resolve();
                return;
            }

            fabric.Image.fromURL(pdfDataUrl, function (img) {
                canvas.setBackgroundImage(img, () => {
                    canvas.renderAll();
                    resolve();
                }, {
                    // Options empty
                });
            });
        });
    },

    setTool(toolName) {
        console.log(`CanvasManager: Switching to tool [${toolName}]`);
    }
};
