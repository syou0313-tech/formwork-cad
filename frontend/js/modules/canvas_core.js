
import { state } from './state.js';
import * as UI from './ui.js';

// Configuration Constants
const CONFIG = {
    ZOOM_MIN: 0.05,
    ZOOM_MAX: 20,
    ZOOM_SPEED: 0.999,
    CANVAS_BG: '#e5e5e5'
};

export const CanvasManager = {
    // Core Instance
    canvas: null,

    // State Management
    state: {
        isInitialized: false,
        pdfDoc: null,
        currentPage: 1,
        pageData: {}, // { [page]: { objects: [], viewport: [] } }
        currentTool: 'select', // 'select' | 'pan'
        isPanning: false,
        lastMouse: { x: 0, y: 0 }
    },

    /**
     * Initialize the Canvas Manager
     * Idempotent: Can be called multiple times safely
     */
    init() {
        console.log("[CanvasManager] Initializing...");

        if (this.state.isInitialized) {
            console.log("[CanvasManager] Already initialized. Skipping DOM binding.");
            this.ensureCanvas(); // Just ensure canvas exists
            return;
        }

        // Config PDF.js Worker
        if (window.pdfjsLib && !window.pdfjsLib.GlobalWorkerOptions.workerSrc) {
            window.pdfjsLib.GlobalWorkerOptions.workerSrc = 'https://cdnjs.cloudflare.com/ajax/libs/pdf.js/2.16.105/pdf.worker.min.js';
        }

        // 1. Bind DOM Events (Once)
        this.bindDomEvents();

        // 2. Setup Canvas
        this.ensureCanvas();

        this.state.isInitialized = true;
        console.log("[CanvasManager] Initialization Complete.");
    },

    /**
     * Ensure Fabric Canvas exists.
     * Re-creates it if missing (Self-Healing).
     */
    ensureCanvas() {
        const canvasEl = document.getElementById('takeoff-canvas');
        if (!canvasEl) {
            console.warn("[CanvasManager] Canvas element not found in DOM.");
            return false;
        }

        if (this.canvas) {
            // Check if underlying element is still valid
            // Fabric sometimes loses context if DOM is swapped
            return true;
        }

        const wrapper = document.querySelector('.takeoff-canvas-wrapper');
        if (!wrapper) return false;

        console.log("[CanvasManager] Creating new Fabric Canvas...");
        this.canvas = new fabric.Canvas('takeoff-canvas', {
            width: wrapper.clientWidth,
            height: wrapper.clientHeight,
            backgroundColor: CONFIG.CANVAS_BG,
            selection: true,
            fireRightClick: true,
            stopContextMenu: true
        });

        // Bind Canvas-Specific Events
        this.bindCanvasEvents();

        // Resize Observer
        window.addEventListener('resize', () => this.resizeCanvas());

        return true;
    },

    /**
     * Bind DOM Level Events (Buttons, Inputs)
     * Independent of Canvas lifecycle
     */
    bindDomEvents() {
        // PDF Upload
        const pdfBtn = document.getElementById('takeoff-pdf-btn');
        const pdfInput = document.getElementById('takeoff-pdf-input');

        if (pdfBtn && pdfInput) {
            // Remove old listeners by cloning
            const newBtn = pdfBtn.cloneNode(true);
            pdfBtn.parentNode.replaceChild(newBtn, pdfBtn);

            newBtn.addEventListener('click', () => {
                console.log("[CanvasManager] PDF Upload Button Clicked");
                pdfInput.click();
            });

            pdfInput.onchange = (e) => this.handlePDFUpload(e);
        }

        // Navigation
        const prevBtn = document.getElementById('pdf-prev-btn');
        const nextBtn = document.getElementById('pdf-next-btn');
        if (prevBtn) prevBtn.onclick = () => this.changePage(-1);
        if (nextBtn) nextBtn.onclick = () => this.changePage(1);

        // Toolbar
        const tools = {
            'tool-pan': () => this.setTool('pan'),
            'tool-select': () => this.setTool('select'),
            'zoom-in-btn': () => this.actionZoom(1.1),
            'zoom-out-btn': () => this.actionZoom(0.9),
            'zoom-fit-btn': () => this.actionZoomFit()
        };

        Object.entries(tools).forEach(([id, handler]) => {
            const el = document.getElementById(id);
            if (el) el.onclick = handler;
        });
    },

    /**
     * Bind Canvas Level Events (Mouse interactions)
     */
    bindCanvasEvents() {
        if (!this.canvas) return;

        // Zoom (Wheel)
        this.canvas.on('mouse:wheel', (opt) => {
            const delta = opt.e.deltaY;
            let zoom = this.canvas.getZoom();
            zoom *= Math.pow(CONFIG.ZOOM_SPEED, delta);

            // Constrain
            zoom = Math.max(CONFIG.ZOOM_MIN, Math.min(CONFIG.ZOOM_MAX, zoom));

            this.canvas.zoomToPoint({ x: opt.e.offsetX, y: opt.e.offsetY }, zoom);
            opt.e.preventDefault();
            opt.e.stopPropagation();
        });

        // Pan & Tool Interaction
        this.canvas.on('mouse:down', (opt) => {
            const evt = opt.e;
            const isAlt = evt.altKey;

            if (this.state.currentTool === 'pan' || isAlt) {
                this.state.isPanning = true;
                this.canvas.selection = false;
                this.state.lastMouse = { x: evt.clientX, y: evt.clientY };
                this.canvas.defaultCursor = 'grabbing';
            }
        });

        this.canvas.on('mouse:move', (opt) => {
            if (this.state.isPanning && opt.e) {
                const e = opt.e;
                const vpt = this.canvas.viewportTransform;
                vpt[4] += e.clientX - this.state.lastMouse.x;
                vpt[5] += e.clientY - this.state.lastMouse.y;
                this.canvas.requestRenderAll();
                this.state.lastMouse = { x: e.clientX, y: e.clientY };
            }
        });

        this.canvas.on('mouse:up', () => {
            if (this.state.isPanning) {
                this.canvas.setViewportTransform(this.canvas.viewportTransform);
                this.state.isPanning = false;
                this.canvas.defaultCursor = 'default';
                this.updateCursor(); // Restore correct cursor/selection
            }
        });
    },

    resizeCanvas() {
        if (!this.canvas) return;
        const wrapper = document.querySelector('.takeoff-canvas-wrapper');
        if (wrapper) {
            this.canvas.setDimensions({
                width: wrapper.clientWidth,
                height: wrapper.clientHeight
            });
            this.canvas.renderAll();
        }
    },

    /**
     * Switch Tools
     * @param {string} toolName 'select' | 'pan'
     */
    setTool(toolName) {
        this.state.currentTool = toolName;
        console.log(`[CanvasManager] Tool switched to: ${toolName}`);

        // Update UI
        const btnPan = document.getElementById('tool-pan');
        const btnSelect = document.getElementById('tool-select');
        if (btnPan) btnPan.style.background = (toolName === 'pan') ? '#e2e8f0' : 'white';
        if (btnSelect) btnSelect.style.background = (toolName === 'select') ? '#e2e8f0' : 'white';

        this.updateCursor();
    },

    updateCursor() {
        if (!this.canvas) return;
        if (this.state.currentTool === 'pan') {
            this.canvas.defaultCursor = 'grab';
            this.canvas.selection = false;
        } else {
            this.canvas.defaultCursor = 'default';
            this.canvas.selection = true;
        }
        this.canvas.discardActiveObject();
        this.canvas.requestRenderAll();
    },

    // ------------------------------------
    // Action: Zoom Helpers
    // ------------------------------------
    actionZoom(factor) {
        if (!this.canvas) return;
        let zoom = this.canvas.getZoom();
        zoom *= factor;
        zoom = Math.max(CONFIG.ZOOM_MIN, Math.min(CONFIG.ZOOM_MAX, zoom));
        this.canvas.setZoom(zoom);
        this.canvas.requestRenderAll();
    },

    actionZoomFit() {
        if (!this.canvas) return;
        const bg = this.canvas.backgroundImage;
        if (!bg) return;

        const canvasW = this.canvas.getWidth();
        const canvasH = this.canvas.getHeight();
        const imgW = bg.width;
        const imgH = bg.height;

        if (!imgW || !imgH) return;

        const scaleX = canvasW / imgW;
        const scaleY = canvasH / imgH;
        let scale = Math.min(scaleX, scaleY) * 0.95; // 95% fit

        this.canvas.setZoom(scale);

        const vpt = this.canvas.viewportTransform;
        vpt[0] = scale;
        vpt[3] = scale;

        // Center
        vpt[4] = (canvasW - imgW * scale) / 2;
        vpt[5] = (canvasH - imgH * scale) / 2;

        this.canvas.setViewportTransform(vpt);
        this.canvas.requestRenderAll();
        console.log("[CanvasManager] Zoom Fit applied.");
    },

    // ------------------------------------
    // PDF Handling
    // ------------------------------------
    async handlePDFUpload(e) {
        const file = e.target.files[0];
        if (!file || file.type !== 'application/pdf') {
            UI.showToast('Please select a PDF file.', 'error');
            return;
        }

        UI.showToast('Loading PDF...');

        // Config Worker if not set (Self-Healing)
        if (window.pdfjsLib && !window.pdfjsLib.GlobalWorkerOptions.workerSrc) {
            window.pdfjsLib.GlobalWorkerOptions.workerSrc = 'https://cdnjs.cloudflare.com/ajax/libs/pdf.js/2.16.105/pdf.worker.min.js';
        }

        try {
            const arrayBuffer = await file.arrayBuffer();
            this.state.pdfDoc = await pdfjsLib.getDocument(arrayBuffer).promise;

            console.log(`[CanvasManager] PDF Loaded. Pages: ${this.state.pdfDoc.numPages}`);

            // Show Nav
            const nav = document.getElementById('pdf-nav-controls');
            if (nav) nav.style.display = 'flex';

            this.renderPageListUI();

            // Reset state
            this.state.pageData = {};
            this.state.currentPage = 1;

            // Ensure canvas is ready
            this.ensureCanvas();

            await this.loadPage(this.state.currentPage);

            // Initial Fit
            setTimeout(() => this.actionZoomFit(), 100);

            UI.showToast('PDF Loaded Successfully.');

        } catch (error) {
            console.error('[CanvasManager] PDF Load Error:', error);
            UI.showToast('Failed to load PDF.', 'error');
        }
    },

    async changePage(offset) {
        if (!this.state.pdfDoc) return;
        const nextPage = this.state.currentPage + offset;

        if (nextPage >= 1 && nextPage <= this.state.pdfDoc.numPages) {
            // Save current state
            this.savePageState(this.state.currentPage);

            // Switch
            this.state.currentPage = nextPage;
            await this.loadPage(nextPage);

            // Restore state
            this.restorePageState(nextPage);

            this.updatePageListHighlight();
        }
    },

    async loadPage(pageNum) {
        const page = await this.state.pdfDoc.getPage(pageNum);
        const viewport = page.getViewport({ scale: 2.0 }); // High res render

        // Render to temporary canvas
        const tempCanvas = document.createElement('canvas');
        const context = tempCanvas.getContext('2d');
        tempCanvas.height = viewport.height;
        tempCanvas.width = viewport.width;

        await page.render({
            canvasContext: context,
            viewport: viewport
        }).promise;

        const dataUrl = tempCanvas.toDataURL('image/png');
        await this.setBackgroundImage(dataUrl);

        // Update UI
        const display = document.getElementById('pdf-page-display');
        if (display) display.textContent = `${pageNum} / ${this.state.pdfDoc.numPages}`;
    },

    setBackgroundImage(url) {
        return new Promise((resolve) => {
            if (!this.canvas) {
                resolve();
                return;
            }
            fabric.Image.fromURL(url, (img) => {
                img.selectable = false;
                img.evented = false;
                this.canvas.setBackgroundImage(img, () => {
                    this.canvas.renderAll();
                    resolve();
                }, { originX: 'left', originY: 'top' });
            });
        });
    },

    renderPageListUI() {
        const listContainer = document.getElementById('pdf-page-list');
        const outer = document.getElementById('pdf-page-list-container');
        if (!listContainer || !outer) return;

        outer.style.display = 'block';
        listContainer.innerHTML = '';

        for (let i = 1; i <= this.state.pdfDoc.numPages; i++) {
            const btn = document.createElement('div');
            btn.className = 'pdf-page-item';
            btn.style.padding = '5px 10px';
            btn.style.cursor = 'pointer';
            btn.style.borderBottom = '1px solid #eee';
            btn.style.fontSize = '0.9rem';
            btn.textContent = `Page ${i}`;
            btn.dataset.page = i;

            if (i === this.state.currentPage) btn.style.background = '#e2e8f0';

            btn.onclick = () => {
                const diff = i - this.state.currentPage;
                if (diff !== 0) this.changePage(diff);
            };
            listContainer.appendChild(btn);
        }
    },

    updatePageListHighlight() {
        const listContainer = document.getElementById('pdf-page-list');
        if (!listContainer) return;

        Array.from(listContainer.children).forEach(child => {
            const p = parseInt(child.dataset.page);
            if (p === this.state.currentPage) {
                child.style.background = '#e2e8f0';
                child.style.fontWeight = 'bold';
            } else {
                child.style.background = 'white';
                child.style.fontWeight = 'normal';
            }
        });
    },

    // ------------------------------------
    // State Persistence
    // ------------------------------------
    savePageState(pageNum) {
        if (!this.canvas) return;
        const json = this.canvas.toJSON(['id', 'elementId', 'customProps']); // Whitelist custom props
        this.state.pageData[pageNum] = {
            objects: json.objects,
            viewport: this.canvas.viewportTransform
        };
        console.log(`[CanvasManager] Saved Page ${pageNum}`);
    },

    restorePageState(pageNum) {
        if (!this.canvas) return;

        // Clear current objects (keep bg)
        // this.canvas.clear(); // Clears everything including bg
        this.canvas.remove(...this.canvas.getObjects());

        const data = this.state.pageData[pageNum];
        if (data) {
            // Restore objects
            if (data.objects) {
                fabric.util.enlivenObjects(data.objects, (objs) => {
                    objs.forEach(o => this.canvas.add(o));
                    this.canvas.renderAll();
                });
            }
            // Restore View
            if (data.viewport) {
                this.canvas.setViewportTransform(data.viewport);
            }
        } else {
            // New Page: Zoom Fit
            this.actionZoomFit();
        }
    }
};
