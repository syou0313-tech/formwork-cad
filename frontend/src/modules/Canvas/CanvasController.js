import { GeometryUtils } from '../../utils/GeometryUtils.js';

/**
 * Canvas Controller (Logic Layer)
 * Wraps Fabric.js and PDF.js. Pure logic, no UI code.
 */

// Config
const C = {
    ZOOM_MIN: 0.05,
    ZOOM_MAX: 20,
    BG_COLOR: '#e5e5e5'
};

export class CanvasController {
    constructor(canvasId, wrapperId) {
        this.canvasId = canvasId;
        this.wrapperId = wrapperId;
        this.fabricCanvas = null;
        this.pdfDoc = null;

        // State
        this.state = {
            currentPage: 1,
            scale: 1, // Canvas View Scale
            isPanning: false,
            lastMouse: { x: 0, y: 0 },
            currentTool: 'select', // select | pan | line | rect | calibration
            pageData: {}, // Persistence

            // Measurement
            calibrationRatio: null, // meters per pixel
            isCalibrating: false
        };

        // Bind Resize
        this._resizeHandler = this.resize.bind(this);
    }

    /**
     * Get current page image as DataURL
     */
    getCurrentPageImage() {
        if (!this.fabricCanvas || !this.fabricCanvas.backgroundImage) return null;
        const bg = this.fabricCanvas.backgroundImage;
        if (bg instanceof HTMLImageElement) return bg.src;
        if (bg instanceof HTMLCanvasElement) return bg.toDataURL();
        if (bg.toDataURL) return bg.toDataURL();
        return null;
    }

    /**
     * Initialize Fabric Canvas
     */
    init() {
        if (this.fabricCanvas) return;

        const wrapper = document.getElementById(this.wrapperId);
        if (!wrapper) throw new Error("Canvas Wrapper not found");

        console.log("[Controller] Initializing Fabric for", this.canvasId);
        console.log("[Controller] Version: 2.1 (Fix Applied: Editable Labels & No Enum Warnings)");

        this.initFabric();
        // this.setupObservers(); // Undefined method removed
        // this.setupSnapping(); // Handled in _setupEvents _getSnappingPoint
    }

    initFabric() {
        const wrapper = document.getElementById(this.wrapperId);
        this.fabricCanvas = new fabric.Canvas(this.canvasId, {
            width: wrapper.clientWidth,
            height: wrapper.clientHeight,
            backgroundColor: C.BG_COLOR,
            selection: true,
            backgroundColor: C.BG_COLOR,
            selection: true,
            preserveObjectStacking: true // Layer control requirement
        });

        // Optimize rendering
        this.fabricCanvas.renderOnAddRemove = false;

        this._setupEvents();
        window.addEventListener('resize', this._resizeHandler);
    }

    /**
     * Cleanup (Crucial for SPA)
     */
    destroy() {
        if (this.fabricCanvas) {
            console.log("[Controller] Destroying Fabric instance");
            this.fabricCanvas.dispose(); // Fabric's cleanup
            this.fabricCanvas = null;
        }
        window.removeEventListener('resize', this._resizeHandler);
    }

    resize() {
        if (!this.fabricCanvas) return;
        const wrapper = document.getElementById(this.wrapperId);
        if (wrapper) {
            this.fabricCanvas.setDimensions({
                width: wrapper.clientWidth,
                height: wrapper.clientHeight
            });
            this.fabricCanvas.renderAll();
        }
    }

    // ------------------------------------------
    // Calibration & Measurement & Labeling
    // ------------------------------------------

    startCalibration() {
        this.setTool('line');
        this.state.isCalibrating = true;
        this.state.calibrationRatio = null;
    }

    setCalibration(pixelDistance, realMeters) {
        if (pixelDistance <= 0 || realMeters <= 0) return;
        this.state.calibrationRatio = realMeters / pixelDistance;
        this.state.isCalibrating = false;
        console.log(`[Calibration] Set: 1px = ${this.state.calibrationRatio.toFixed(6)}m`);
        return this.state.calibrationRatio;
    }

    /**
     * Toggle visibility of objects by category
     * @param {string} category 
     * @param {boolean} visible 
     */
    toggleLayer(category, visible) {
        if (!this.fabricCanvas) return;

        this.fabricCanvas.getObjects().forEach(obj => {
            // Check category (default to 'general' if missing)
            const cat = obj.category || 'general';

            // Loose match (e.g. 'wall' matches 'wall')
            // Or handle specific mapping if categories differ from UI
            if (cat === category) {
                obj.visible = visible;
                obj.evented = visible; // disable interaction if hidden
            }
        });

        this.fabricCanvas.discardActiveObject(); // Deselect to avoid ghost controls
        this.fabricCanvas.requestRenderAll();
    }

    /**
     * Update properties of the active object
     * @param {Object} props { label, category, color }
     */
    updateActiveObject(props) {
        if (!this.fabricCanvas) return;
        const active = this.fabricCanvas.getActiveObject();
        if (!active) return;

        // Update Data
        if (props.label !== undefined) active.set('label', props.label);
        if (props.category !== undefined) active.set('category', props.category);

        // Update Visuals
        if (props.color) {
            active.set('stroke', props.color);
            if (active.type === 'rect') {
                // simple rgba conversion for fill
                active.set('fill', props.color.replace(')', ', 0.2)').replace('rgb', 'rgba'));
            }
        }

        this.fabricCanvas.requestRenderAll();
        return active;
    }

    /**
     * Get measurement of a shape
     * @param {fabric.Object} shape 
     */
    getMeasurement(shape) {
        if (!this.state.calibrationRatio) return null;

        const ratio = this.state.calibrationRatio;
        const label = shape.label || '(無題)';
        const category = shape.category || 'general';

        if (shape.type === 'line') {
            const dx = shape.x2 - shape.x1;
            const dy = shape.y2 - shape.y1;
            const pxLen = Math.sqrt(dx * dx + dy * dy);
            return {
                type: 'length',
                value: pxLen * ratio,
                unit: 'm',
                label,
                category
            };
        } else if (shape.type === 'rect') {
            const w = shape.width * shape.scaleX;
            const h = shape.height * shape.scaleY;
            return {
                type: 'area',
                value: (w * ratio) * (h * ratio),
                unit: 'm²',
                label,
                category
            };
        }
        return null;
    }

    // ------------------------------------------
    // PDF Handling
    // ------------------------------------------

    async loadPDF(arrayBuffer) {
        if (window.pdfjsLib && !window.pdfjsLib.GlobalWorkerOptions.workerSrc) {
            window.pdfjsLib.GlobalWorkerOptions.workerSrc = 'https://cdnjs.cloudflare.com/ajax/libs/pdf.js/2.16.105/pdf.worker.min.js';
        }

        this.pdfDoc = await pdfjsLib.getDocument(arrayBuffer).promise;
        this.state.currentPage = 1;
        this.state.pageData = {};

        await this.renderPage(1);

        return { numPages: this.pdfDoc.numPages };
    }

    async renderPage(pageNum) {
        if (!this.fabricCanvas || !this.pdfDoc) return;

        this._savePageState(this.state.currentPage);
        this.state.currentPage = pageNum;

        const page = await this.pdfDoc.getPage(pageNum);
        const viewport = page.getViewport({ scale: 2.0 });

        const tempCanvas = document.createElement('canvas');
        const ctx = tempCanvas.getContext('2d');
        tempCanvas.width = viewport.width;
        tempCanvas.height = viewport.height;

        await page.render({ canvasContext: ctx, viewport: viewport }).promise;

        const dataUrl = tempCanvas.toDataURL();

        return new Promise((resolve) => {
            fabric.Image.fromURL(dataUrl, (img) => {
                if (!this.fabricCanvas) return;

                img.selectable = false;
                img.evented = false;

                this.fabricCanvas.clear();

                this.fabricCanvas.setBackgroundImage(img, () => {
                    this._restorePageState(pageNum);
                    if (!this.state.pageData[pageNum]) {
                        this.zoomToFit();
                    }
                    this.fabricCanvas.renderAll();
                    resolve();
                }, { originX: 'left', originY: 'top' });
            });
        });
    }

    // ------------------------------------------
    // Tools & Zoom
    // ------------------------------------------

    setTool(tool) {
        this.state.currentTool = tool;
        if (!this.fabricCanvas) return;

        // Reset
        this.fabricCanvas.isDrawingMode = false;
        this.fabricCanvas.selection = false;
        this.fabricCanvas.discardActiveObject();
        this.fabricCanvas.defaultCursor = 'default';

        // Configure per tool
        switch (tool) {
            case 'pan':
                this.fabricCanvas.defaultCursor = 'grab';
                break;
            case 'select':
                this.fabricCanvas.selection = true;
                break;
            case 'line':
            case 'rect':
                this.fabricCanvas.defaultCursor = 'crosshair';
                break;
        }

        this.fabricCanvas.requestRenderAll();
        return tool;
    }

    zoom(factor) {
        if (!this.fabricCanvas) return;
        let z = this.fabricCanvas.getZoom();
        z *= factor;
        z = Math.max(C.ZOOM_MIN, Math.min(C.ZOOM_MAX, z));
        this.fabricCanvas.setZoom(z); // Zoom is 0,0 based
        this.fabricCanvas.requestRenderAll();
    }

    zoomToFit() {
        if (!this.fabricCanvas) return;
        const bg = this.fabricCanvas.backgroundImage;
        if (!bg) return;

        const cw = this.fabricCanvas.getWidth();
        const ch = this.fabricCanvas.getHeight();
        const scale = Math.min(cw / bg.width, ch / bg.height) * 0.95;

        this.fabricCanvas.setZoom(scale);

        // Center
        const vpt = this.fabricCanvas.viewportTransform;
        vpt[0] = scale;
        vpt[3] = scale;
        vpt[4] = (cw - bg.width * scale) / 2;
        vpt[5] = (ch - bg.height * scale) / 2;

        this.fabricCanvas.setViewportTransform(vpt);
        this.fabricCanvas.requestRenderAll();
    }

    // ------------------------------------------
    // Internal Events & State
    // ------------------------------------------

    _setupEvents() {
        const c = this.fabricCanvas;

        // Wheel Zoom
        c.on('mouse:wheel', (opt) => {
            const delta = opt.e.deltaY;
            let zoom = c.getZoom();
            zoom *= Math.pow(0.999, delta);
            zoom = Math.max(C.ZOOM_MIN, Math.min(C.ZOOM_MAX, zoom));

            c.zoomToPoint({ x: opt.e.offsetX, y: opt.e.offsetY }, zoom);
            opt.e.preventDefault();
            opt.e.stopPropagation();
        });

        // Mouse Down
        c.on('mouse:down', (opt) => {
            const evt = opt.e;
            const pointer = c.getPointer(evt);

            // 1. Pan Mode
            if (this.state.currentTool === 'pan' || evt.altKey) {
                this.state.isPanning = true;
                this.state.lastMouse = { x: evt.clientX, y: evt.clientY };
                c.defaultCursor = 'grabbing';
                c.selection = false;
                return;
            }

            // 2. Drawing Mode
            if (['line', 'rect'].includes(this.state.currentTool)) {
                this.state.isDrawing = true;

                // Snapping on Start
                const startPos = this._getSnappingPoint(pointer);
                this.state.startPoint = startPos;

                if (this.state.currentTool === 'line') {
                    const points = [startPos.x, startPos.y, startPos.x, startPos.y];
                    this.state.activeShape = new fabric.Line(points, {
                        strokeWidth: 2 / c.getZoom(),
                        stroke: 'red',
                        originX: 'center',
                        originY: 'center',
                        selectable: false,
                        evented: false,
                        id: Date.now()
                    });
                } else if (this.state.currentTool === 'rect') {
                    this.state.activeShape = new fabric.Rect({
                        left: startPos.x,
                        top: startPos.y,
                        width: 0,
                        height: 0,
                        fill: 'rgba(255, 0, 0, 0.2)',
                        stroke: 'red',
                        strokeWidth: 2 / c.getZoom(),
                        selectable: false,
                        evented: false,
                        id: Date.now()
                    });
                }

                c.add(this.state.activeShape);
            }
        });

        // Mouse Move
        c.on('mouse:move', (opt) => {
            const evt = opt.e;
            let pointer = c.getPointer(evt);

            if (this.state.isPanning && evt) {
                const vpt = c.viewportTransform;
                vpt[4] += evt.clientX - this.state.lastMouse.x;
                vpt[5] += evt.clientY - this.state.lastMouse.y;
                c.requestRenderAll();
                this.state.lastMouse = { x: evt.clientX, y: evt.clientY };
                return;
            }

            if (this.state.isDrawing && this.state.activeShape) {
                // Apply Snapping
                pointer = this._getSnappingPoint(pointer, this.state.activeShape);

                // Apply Ortho (Shift Key) - Only used for Lines comfortably
                if (evt.shiftKey && this.state.currentTool === 'line') {
                    pointer = this._applyOrtho(this.state.startPoint, pointer);
                }

                if (this.state.currentTool === 'line') {
                    this.state.activeShape.set({ x2: pointer.x, y2: pointer.y });
                } else if (this.state.currentTool === 'rect') {
                    const start = this.state.startPoint;
                    this.state.activeShape.set({
                        left: Math.min(start.x, pointer.x),
                        top: Math.min(start.y, pointer.y),
                        width: Math.abs(pointer.x - start.x),
                        height: Math.abs(pointer.y - start.y)
                    });
                }
                c.requestRenderAll();
            }
        });

        // Mouse Up
        c.on('mouse:up', (opt) => {
            const evt = opt.e;

            // Right Click Logic (Complete/Cancel)
            if (evt.button === 2) { // 2 = Right Click
                if (this.state.isDrawing) {
                    // Finish current drawing immediately
                    this._finishDrawing();
                    this.setTool('select'); // Switch back to select
                } else {
                    // If not drawing, just clear selection or tool
                    this.fabricCanvas.discardActiveObject();
                    this.fabricCanvas.requestRenderAll();
                    this.setTool('select');
                }
                return;
            }

            if (this.state.isPanning) {
                c.setViewportTransform(c.viewportTransform);
                this.state.isPanning = false;
                this.setTool(this.state.currentTool); // Restore cursor
            }

            if (this.state.isDrawing) {
                this._finishDrawing();
                // Stay in drawing mode for continuous input! 
                // Need to start new shape on next mouse down.
                this.state.isDrawing = false; // Reset flag to wait for next down
            }
        });

        // Prevent Context Menu on Canvas
        const lowerCanvas = document.querySelector(`#${this.canvasId}`).parentElement;
        if (lowerCanvas) {
            lowerCanvas.addEventListener('contextmenu', (e) => e.preventDefault());
        }

        // Global Key Listener
        if (!this._keyListenerBound) {
            this._keyListener = this._handleKeyDown.bind(this);
            window.addEventListener('keydown', this._keyListener);
            this._keyListenerBound = true;
        }
    }

    _handleKeyDown(e) {
        // Ignore if inputting text in form
        if (['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target.tagName)) return;

        switch (e.key) {
            case 'Escape':
                this._cancelDrawing();
                this.setTool('select');
                this.fabricCanvas.discardActiveObject();
                this.fabricCanvas.requestRenderAll();
                break;

            case 'Delete':
            case 'Backspace':
                this._deleteActiveObjects();
                break;

            // Add Ctrl+Z here later
        }
    }

    _deleteActiveObjects() {
        if (!this.fabricCanvas) return;
        const active = this.fabricCanvas.getActiveObjects();
        if (active.length) {
            this.fabricCanvas.discardActiveObject();
            active.forEach(obj => {
                this.fabricCanvas.remove(obj);
            });
            this.fabricCanvas.requestRenderAll();
        }
    }

    _cancelDrawing() {
        if (this.state.isDrawing && this.state.activeShape) {
            this.fabricCanvas.remove(this.state.activeShape);
            this.state.activeShape = null;
            this.state.isDrawing = false;
            this.fabricCanvas.requestRenderAll();
        }
    }

    _finishDrawing() {
        if (this.state.activeShape) {
            // Check minimal size
            if (this.state.activeShape.type === 'line') {
                const dx = this.state.activeShape.x2 - this.state.activeShape.x1;
                const dy = this.state.activeShape.y2 - this.state.activeShape.y1;
                if (Math.abs(dx) < 1 && Math.abs(dy) < 1) {
                    this.fabricCanvas.remove(this.state.activeShape);
                    this.state.activeShape = null;
                    return;
                }
            }

            this.state.activeShape.setCoords();
            this.state.activeShape.set({
                selectable: true,
                evented: true
            });

            // Fire event
            this.fabricCanvas.fire('object:added', { target: this.state.activeShape });
            this.state.activeShape = null;
        }
    }

    /**
     * Snap to nearest object points
     */
    _getSnappingPoint(pointer, ignoreObj = null) {
        if (!this.fabricCanvas) return pointer;

        const SNAP_DIST = 10 / this.fabricCanvas.getZoom(); // 10px screen radius
        let bestDist = Infinity;
        let snapX = pointer.x;
        let snapY = pointer.y;

        this.fabricCanvas.getObjects().forEach(obj => {
            if (obj === ignoreObj || !obj.visible) return;
            if (obj.type !== 'line' && obj.type !== 'rect') return;

            // Collect points of interest
            const points = [];
            if (obj.type === 'line') {
                points.push({ x: obj.x1, y: obj.y1 });
                points.push({ x: obj.x2, y: obj.y2 });
            } else if (obj.type === 'rect') {
                const matrix = obj.calcTransformMatrix();
                // 4 corners... complex but for MVP use simplified bounds center or corner?
                // rect.getCoords() returns 4 corners
                const coords = obj.getCoords(); // [{x,y}, ...]
                coords.forEach(p => points.push(p));
            }

            // Find closest
            points.forEach(p => {
                const dx = p.x - pointer.x;
                const dy = p.y - pointer.y;
                const dist = Math.sqrt(dx * dx + dy * dy);

                if (dist < SNAP_DIST && dist < bestDist) {
                    bestDist = dist;
                    snapX = p.x;
                    snapY = p.y;
                }
            });
        });

        return { x: snapX, y: snapY };
    }

    /**
     * Save current canvas state to JSON
     * @returns {Object} Canvas data including pages, calibration, etc.
     */
    saveCanvasData() {
        if (!this.fabricCanvas) return null;

        // Save current page state before export
        if (this.state.currentPage) {
            this._savePageState(this.state.currentPage);
        }

        return {
            pages: this.state.pageData,
            calibration: this.state.calibrationRatio,
            totalPages: this.pdfDoc ? this.pdfDoc.numPages : 0,
            currentPage: this.state.currentPage
        };
    }

    /**
     * Restrict point to Horizontal/Vertical/Diagonal relative to start
     */
    _applyOrtho(start, current) {
        const dx = current.x - start.x;
        const dy = current.y - start.y;
        const angle = Math.atan2(dy, dx) * (180 / Math.PI);
        const length = Math.sqrt(dx * dx + dy * dy);

        // Quantize angle to 0, 45, 90, 135...
        const snapAngle = Math.round(angle / 45) * 45;
        const rad = snapAngle * (Math.PI / 180);

        return {
            x: start.x + Math.cos(rad) * length,
            y: start.y + Math.sin(rad) * length
        };
    }

    _savePageState(pageNum) {
        if (!this.fabricCanvas) return;
        if (pageNum < 1) return;

        const json = this.fabricCanvas.toJSON(['label', 'category', 'id']); // Include custom props
        this.state.pageData[pageNum] = {
            objects: json.objects,
            viewport: this.fabricCanvas.viewportTransform
        };
    }

    _restorePageState(pageNum) {
        if (!this.fabricCanvas) return;
        const data = this.state.pageData[pageNum];

        if (data) {
            if (data.viewport) this.fabricCanvas.setViewportTransform(data.viewport);

            if (data.objects && data.objects.length > 0) {
                fabric.util.enlivenObjects(data.objects, (objs) => {
                    objs.forEach(o => this.fabricCanvas.add(o));
                    this.fabricCanvas.renderAll();
                });
            }
        }
    }

    /**
     * Import raw vectors from API (Hybrid Analysis)
     * @param {Array} vectors [{x1,y1,x2,y2, type:'line'}, ...]
     */
    importVectors(vectors) {
        if (!this.fabricCanvas || !vectors || vectors.length === 0) return;

        // Discard current selection
        this.fabricCanvas.discardActiveObject();

        // 1. Determine Scale Factor
        // PDF analysis (pdfplumber) uses Points (1/72 inch).
        // Fabric.js canvas uses pixels from PDF.js render (usually Scale=2.0).
        // We need to match the coordinate systems.

        let scaleFactorX = 1.0;
        let scaleFactorY = 1.0;

        const bg = this.fabricCanvas.backgroundImage;
        if (bg) {
            // Get vector bounds
            let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
            vectors.forEach(v => {
                minX = Math.min(minX, v.x1, v.x2);
                minY = Math.min(minY, v.y1, v.y2);
                maxX = Math.max(maxX, v.x1, v.x2);
                maxY = Math.max(maxY, v.y1, v.y2);
            });
            const vecWidth = maxX - minX;
            const vecHeight = maxY - minY;

            // Heuristic Not Perfect but robust:
            // If vector bounds are SIGNIFICANTLY smaller than canvas, assume unit mismatch.
            // PDF Points -> PDF.js Pixel (Scale 2.0) approx ratio is 2.78 (72dpi vs 200dpi?)
            // Or simply: 1 pt = 1.333 px (96dpi). 2.0 scale => 2.666.

            // Better approach:
            // We assume the vectors cover the "content" of the page.
            // But safest bet for this phase: Use a fixed multiplier for PDF points to PDF.js (scale 2.0).
            // PDF.js default export scale is often 72 DPI * 2 = 144 DPI?
            // Let's use 2.78 (approx 200/72) as a starting point if bg is huge.

            // Wait, PDFPlumber extracts raw points. PDF.js renders at scale=2.
            // 1 PDF Point = 1/72 inch.
            // PDF.js at scale 1.0 = 72 DPI (1:1). scale 2.0 = 144 DPI.
            // So factor should be exactly 2.0 if pdfplumber returns standard points.
            scaleFactorX = 2.0;
            scaleFactorY = 2.0;
        }

        vectors.forEach(v => {
            if (v.type === 'line') {
                // Apply Scale
                const x1 = v.x1 * scaleFactorX;
                const y1 = v.y1 * scaleFactorY;
                const x2 = v.x2 * scaleFactorX;
                const y2 = v.y2 * scaleFactorY;

                const line = new fabric.Line([x1, y1, x2, y2], {
                    stroke: '#4ade80', // Green-400
                    strokeWidth: 4,
                    strokeLineCap: 'round',
                    originX: 'center',
                    originY: 'center',
                    selectable: true,
                    // Metadata
                    category: 'wall',
                    label: 'W',
                    id: Date.now() + Math.random()
                });
                this.fabricCanvas.add(line);
            } else if (v.type === 'text') {
                // Import Text
                const fontSize = (v.fontSize || 12) * scaleFactorY;
                const textObj = new fabric.Text(v.text, {
                    left: v.x * scaleFactorX,
                    top: v.y * scaleFactorY,
                    fontSize: Math.max(8, fontSize),
                    fill: '#d946ef', // fuchsia-500
                    fontFamily: 'monospace',
                    selectable: true,
                    id: Date.now() + Math.random(),
                    category: 'text',
                    label: v.text
                });
                this.fabricCanvas.add(textObj);
            }
        });

        this.fabricCanvas.requestRenderAll();
        console.log(`[CanvasController] Imported ${vectors.length} vectors with ScaleFactor: ${scaleFactorX}`);

        // Auto-Zoom to new content
        // this.zoomToFit();
    }

    // ------------------------------------------
    // Data Export & Import (AI Integration)
    // ------------------------------------------

    /**
     * Import objects detected by AI (with professional architectural rendering)
     * @param {Array} objects 
     * @param {Object} refSize 
     */
    importAIObjects(objects, refSize = { width: 800, height: 1131 }) {
        if (!this.fabricCanvas) return;
        this.fabricCanvas.discardActiveObject();

        const PIXELS_PER_MM = 0.5; // Scale Factor
        const DEFAULT_WALL_THICKNESS = 200 * PIXELS_PER_MM;
        const DEFAULT_BEAM_WIDTH = 300 * PIXELS_PER_MM;

        // 1. Define Priority (Z-Order & Semantic Power)
        // High priority = Drawn on top (visually) or "Wins" (logically)
        // Estimator's sequence: Column > Wall > Beam > Slab
        const PRIORITY_MAP = {
            'column': { z: 40, label: 'C' },
            'wall': { z: 30, label: 'W' },
            'beam': { z: 20, label: 'G' }, // Girder/Beam
            'slab': { z: 10, label: 'S' }
        };

        const fabricObjects = [];

        // 2. Pre-process and Sort by Priority (Low to High for rendering stack)
        // We want Slab at bottom, Column at top.
        objects.sort((a, b) => {
            const pa = PRIORITY_MAP[a.category] ? PRIORITY_MAP[a.category].z : 0;
            const pb = PRIORITY_MAP[b.category] ? PRIORITY_MAP[b.category].z : 0;
            return pa - pb; // Ascending: Slab(10) -> ... -> Column(40)
        });

        objects.forEach(obj => {
            let shape;
            const geo = obj.geometry;
            const conf = PRIORITY_MAP[obj.category] || { z: 50, label: '?' };

            // Apply Logic based on Category
            if (obj.category === 'slab') {
                // Slab: Fill + Dashed Stroke
                // Professional Insight: Slabs are often bounded by beams.
                // Visual style: Translucent Yellow, Dashed
                shape = new fabric.Rect({
                    left: geo.x, top: geo.y, width: geo.width, height: geo.height,
                    fill: 'rgba(255, 206, 86, 0.2)',
                    stroke: 'orange',
                    strokeWidth: 2,
                    strokeDashArray: [5, 5],
                    selectable: true,
                    zIndex: conf.z,
                    id: obj.id, label: obj.label, category: 'slab',
                    // Custom Prop to identify for subtraction later
                    isReductionProcessingNeeded: true
                });
            }
            else if (obj.category === 'beam') {
                // Beam: Thick Line or Rect
                // Professional Insight: Beams have "Width" (Bottom) and "Sides".
                // Represented as thick line or rect.
                if (obj.type === 'line') {
                    shape = new fabric.Line([geo.x1, geo.y1, geo.x2, geo.y2], {
                        stroke: 'rgba(54, 162, 235, 0.4)',
                        strokeWidth: DEFAULT_BEAM_WIDTH, // Represent Beam Width
                        strokeLineCap: 'butt',
                        fill: 'transparent',
                        selectable: true,
                        zIndex: conf.z,
                        id: obj.id, label: obj.label, category: 'beam'
                    });
                } else if (obj.type === 'rect') {
                    shape = new fabric.Rect({
                        left: geo.x, top: geo.y, width: geo.width, height: geo.height,
                        fill: 'rgba(54, 162, 235, 0.4)',
                        stroke: 'blue', strokeWidth: 1,
                        zIndex: conf.z,
                        id: obj.id, label: obj.label, category: 'beam'
                    });
                }
            }
            else if (obj.category === 'wall') {
                // Wall: Thick Line, Green
                // Professional Insight: Walls stop at Columns.
                if (obj.type === 'line') {
                    shape = new fabric.Line([geo.x1, geo.y1, geo.x2, geo.y2], {
                        stroke: 'rgba(75, 192, 192, 0.6)',
                        strokeWidth: DEFAULT_WALL_THICKNESS,
                        strokeLineCap: 'square', // Square cap to meet columns flush
                        fill: 'transparent',
                        selectable: true,
                        zIndex: conf.z,
                        id: obj.id, label: obj.label, category: 'wall'
                    });
                }
            }
            else if (obj.category === 'column') {
                // Column: Solid Rect, Red (The Anchor)
                // Professional Insight: Columns are absolute.
                shape = new fabric.Rect({
                    left: geo.x, top: geo.y, width: geo.width, height: geo.height,
                    fill: 'rgba(255, 99, 132, 0.7)',
                    stroke: 'red', strokeWidth: 2,
                    selectable: true,
                    zIndex: conf.z,
                    id: obj.id, label: obj.label, category: 'column'
                });
            }

            if (shape) {
                fabricObjects.push(shape);
            }
        });

        // 3. Add to Canvas
        fabricObjects.forEach(o => this.fabricCanvas.add(o));

        // 4. Enforce Z-Order (Visual Layering)
        // Since we added sorted objects, they *should* be in order, but bringToFront ensures it.
        // Also helps with selection priority.
        fabricObjects.forEach(o => this.fabricCanvas.bringToFront(o));

        // 5. Add Labels LAST (Topmost)
        fabricObjects.forEach(o => {
            let cx, cy;
            if (o.type === 'line') {
                cx = (o.x1 + o.x2) / 2;
                cy = (o.y1 + o.y2) / 2;
            } else {
                cx = o.left + (o.width * o.scaleX || 0) / 2;
                cy = o.top + (o.height * o.scaleY || 0) / 2;
            }


            // Label: Editable for CAD Operation
            const text = new fabric.IText(o.label || '', {
                left: cx, top: cy,
                fontSize: 14, fontFamily: 'sans-serif', fontWeight: 'bold',
                fill: '#333',
                backgroundColor: 'rgba(255,255,255,0.8)',
                originX: 'center', originY: 'center',
                selectable: true, evented: true,
                zIndex: 100
            });
            this.fabricCanvas.add(text);
            this.fabricCanvas.bringToFront(text);
        });

        // 6. Professional Calculation: Auto-Deduct Overlaps
        this.calculateDeductions();

        this.fabricCanvas.requestRenderAll();
        console.log("[CanvasController] AI Objects imported with Professional Estimator Logic.");
    }

    /**
     * Calculate deductions (引き算) based on object overlaps using Estimator Logic.
     * Overrides 'deductedArea' property on objects.
     */

    calculateDeductions() {
        if (!this.fabricCanvas) return;
        const objs = this.fabricCanvas.getObjects();

        // 1. Identify Structural Members
        const cols = objs.filter(o => o.category === 'column');
        const beams = objs.filter(o => o.category === 'beam');
        const slabs = objs.filter(o => o.category === 'slab');
        const walls = objs.filter(o => o.category === 'wall');
        const openings = objs.filter(o => o.category === 'opening'); // NEW: Openings

        // Helper aliases
        const { getRect, getOverlapArea, getLineRectOverlapLength } = GeometryUtils;

        // A. Slab Deductions (Slab vs Column/Beam/Opening)
        // Estimator rule: Slab area is NET area (Inner dimensions).
        // If slab rect overlaps with Column or Beam, deduct that area.
        slabs.forEach(slab => {
            const slabRect = getRect(slab);
            let deductionPx = 0;
            const logDetails = [];

            // A-1. Slab vs Column
            cols.forEach(col => {
                const overlap = getOverlapArea(slabRect, getRect(col));
                if (overlap > 0) {
                    deductionPx += overlap;
                    logDetails.push(`Col:${col.label}`);
                }
            });

            // A-2. Slab vs Beam (Rects only for now, ignoring lines complexity)
            beams.forEach(beam => {
                if (beam.type !== 'rect') return; // Skip line beams for simple Area calc
                const overlap = getOverlapArea(slabRect, getRect(beam));
                if (overlap > 0) {
                    deductionPx += overlap;
                    logDetails.push(`Beam:${beam.label}`);
                }
            });

            // A-3. Slab vs Opening
            openings.forEach(op => {
                const overlap = getOverlapArea(slabRect, getRect(op));
                if (overlap > 0) {
                    deductionPx += overlap;
                    logDetails.push(`Op:${op.label}`);
                }
            });

            // Store result in Object
            slab.deductedAreaPx = deductionPx;
            slab.netAreaPx = Math.max(0, (slabRect.width * slabRect.height) - deductionPx); // Prevent negative

            // Visual Feedback (Console for now, UI later)
            if (deductionPx > 0) {
                console.log(`[Deduction] Slab ${slab.label}: -${deductionPx.toFixed(0)}px² (${logDetails.join(', ')})`);
            }
        });

        // B. Wall Deductions (Wall Line vs Column/Opening)
        // Estimator rule: Wall length stops at Column face.
        // Implementation: Calculate overlap length to deduct from the raw length.
        walls.forEach(wall => {
            if (wall.type !== 'line') return;

            let deductionPx = 0; // Length in px
            const wallCoords = { x1: wall.x1, y1: wall.y1, x2: wall.x2, y2: wall.y2 };
            const logDetails = [];

            // B-1. Wall vs Column
            cols.forEach(col => {
                const overlapLen = getLineRectOverlapLength(wallCoords, getRect(col));
                if (overlapLen > 0) {
                    deductionPx += overlapLen;
                    logDetails.push(`Col:${col.label}`);
                }
            });

            // B-2. Wall vs Opening
            openings.forEach(op => {
                const overlapLen = getLineRectOverlapLength(wallCoords, getRect(op));
                if (overlapLen > 0) {
                    deductionPx += overlapLen;
                    logDetails.push(`Op:${op.label}`);
                }
            });

            wall.deductedLengthPx = deductionPx;

            const rawLen = Math.sqrt((wall.x2 - wall.x1) ** 2 + (wall.y2 - wall.y1) ** 2);
            wall.netLengthPx = Math.max(0, rawLen - deductionPx);

            if (deductionPx > 0) {
                console.log(`[Deduction] Wall ${wall.label}: -${deductionPx.toFixed(0)}px (${logDetails.join(', ')})`);
            }
        });
    }

    /**
     * Export all estimation data from all pages
     */
    exportEstimationData() {
        const results = [];

        // 1. Current Page Items
        this._savePageState(this.state.currentPage); // Sync Buffer

        // 2. Iterate All Pages
        Object.keys(this.state.pageData).forEach(pageNum => {
            const data = this.state.pageData[pageNum];
            if (!data || !data.objects) return;

            data.objects.forEach(obj => {
                if (obj.type === 'line' || obj.type === 'rect') {
                    const measurement = this._calculateRawMeasurement(obj);
                    if (measurement) {
                        results.push({
                            page: parseInt(pageNum),
                            id: obj.id,
                            label: obj.label || '(無題)',
                            category: obj.category || 'general',
                            type: measurement.type,
                            value: measurement.value,
                            unit: measurement.unit
                        });
                    }
                }
            });
        });

        return results;
    }

    _calculateRawMeasurement(obj) {
        if (!this.state.calibrationRatio) return null;
        const ratio = this.state.calibrationRatio;

        if (obj.type === 'line') {
            const dx = obj.x2 - obj.x1;
            const dy = obj.y2 - obj.y1;
            const pxLen = Math.sqrt(dx * dx + dy * dy);
            return { type: 'length', value: pxLen * ratio, unit: 'm' };
        } else if (obj.type === 'rect') {
            const w = obj.width * obj.scaleX;
            const h = obj.height * obj.scaleY;
            return { type: 'area', value: (w * ratio) * (h * ratio), unit: 'm²' };
        }
        return null;
    }
    exportAsImage() {
        if (!this.fabricCanvas) return null;

        const bg = this.fabricCanvas.backgroundImage;
        let options = {
            format: 'png',
            multiplier: 2 // High Resolution
        };

        // If we have a background PDF, match its dimensions
        if (bg) {
            // Background is usually scaled to fit or 1:1. 
            // We want to export the full abstract dimension of the background.
            // Fabric background image has .width, .height (original)
            // But we need to account for how it is scaled on canvas? 
            // In renderPage, we do setBackgroundImage without scaling properties other than fit?
            // Actually, in renderPage: this.fabricCanvas.setBackgroundImage(img, ...)

            // To be safe, let's just use the multiplier on the current viewport but 
            // we really want the "Full Content" export.

            // Strategy: 
            // 1. Save current viewport info
            // 2. Zoom to fit the entire background (scale = 1 relative to BG?)
            //    Actually, if we set viewport to identity, we act as if unzoomed.
            //    If we pass { width: bg.width, height: bg.height } to toDataURL, fabric exports that region.

            options.width = bg.width * (bg.scaleX || 1);
            options.height = bg.height * (bg.scaleY || 1);

            // Ensure no cropping
            options.left = 0;
            options.top = 0;
        }

        // Reset viewport for full export
        const vpt = this.fabricCanvas.viewportTransform;
        this.fabricCanvas.setViewportTransform([1, 0, 0, 1, 0, 0]);

        // We probably don't need to change Zoom if we are using viewportTransform identity?
        // But to be sure, reset zoom to 1.
        const zoom = this.fabricCanvas.getZoom();
        this.fabricCanvas.setZoom(1);

        const dataUrl = this.fabricCanvas.toDataURL(options);

        // Restore view
        this.fabricCanvas.setViewportTransform(vpt);
        this.fabricCanvas.setZoom(zoom);

        return dataUrl;
    }
}

