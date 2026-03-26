// Complete CAD Feature Implementation
// This file contains all missing implementations for Line, Circle, Text, Copy/Paste

import { Line, Circle, IText } from 'fabric';

// ============================================================================
// STEP 1: Add State Variables (insert after line 104)
// ============================================================================

// Line drawing state
const [isDrawingLine, setIsDrawingLine] = useState(false);
const lineStartRef = useRef<{ x: number; y: number } | null>(null);
const tempLineRef = useRef<Line | null>(null);

// Circle drawing state
const [isDrawingCircle, setIsDrawingCircle] = useState(false);
const circleStartRef = useRef<{ x: number; y: number } | null>(null);
const tempCircleRef = useRef<Circle | null>(null);

// Clipboard for Copy/Paste
const clipboardRef = useRef<FabricObject | null>(null);

// ============================================================================
// STEP 2: Line Drawing Handler (insert before canvas initialization)
// ============================================================================

const handleLineClick = useCallback((pointer: Point) => {
    const canvas = fabricCanvasRef.current;
    if (!canvas) return;

    if (!lineStartRef.current) {
        // First click: set start point
        lineStartRef.current = pointer;
        setIsDrawingLine(true);

        // Create temporary line for preview
        const line = new Line([pointer.x, pointer.y, pointer.x, pointer.y], {
            stroke: layers.find(l => l.id === activeLayerId)?.color || 'black',
            strokeWidth: 2,
            selectable: false,
            evented: false
        });
        canvas.add(line);
        tempLineRef.current = line;
        canvas.renderAll();
    } else {
        // Second click: finalize line
        if (tempLineRef.current) {
            canvas.remove(tempLineRef.current);
        }

        const line = new Line(
            [lineStartRef.current.x, lineStartRef.current.y, pointer.x, pointer.y],
            {
                stroke: layers.find(l => l.id === activeLayerId)?.color || 'black',
                strokeWidth: 2,
                layerId: activeLayerId
            }
        );
        (line as any).layerId = activeLayerId;
        canvas.add(line);

        // Reset
        lineStartRef.current = null;
        tempLineRef.current = null;
        setIsDrawingLine(false);

        canvas.renderAll();
        console.log('✅ Line created');
    }
}, [activeLayerId, layers]);

// Line preview on mouse move
useEffect(() => {
    if (!fabricCanvasRef.current || !isDrawingLine) return;
    const canvas = fabricCanvasRef.current;

    const handleMouseMove = (opt: any) => {
        if (!lineStartRef.current || !tempLineRef.current) return;
        const pointer = canvas.getPointer(opt.e);

        tempLineRef.current.set({
            x2: pointer.x,
            y2: pointer.y
        });
        canvas.renderAll();
    };

    canvas.on('mouse:move', handleMouseMove);
    return () => {
        canvas.off('mouse:move', handleMouseMove);
    };
}, [isDrawingLine]);

// ============================================================================
// STEP 3: Circle Drawing Handler
// ============================================================================

const handleCircleClick = useCallback((pointer: Point) => {
    const canvas = fabricCanvasRef.current;
    if (!canvas) return;

    if (!circleStartRef.current) {
        // First click: set center
        circleStartRef.current = pointer;
        setIsDrawingCircle(true);

        // Create temporary circle for preview
        const circle = new Circle({
            left: pointer.x,
            top: pointer.y,
            radius: 1,
            stroke: layers.find(l => l.id === activeLayerId)?.color || 'black',
            strokeWidth: 2,
            fill: 'transparent',
            selectable: false,
            evented: false,
            originX: 'center',
            originY: 'center'
        });
        canvas.add(circle);
        tempCircleRef.current = circle;
        canvas.renderAll();
    } else {
        // Second click: set radius
        if (tempCircleRef.current) {
            canvas.remove(tempCircleRef.current);
        }

        const radius = Math.sqrt(
            Math.pow(pointer.x - circleStartRef.current.x, 2) +
            Math.pow(pointer.y - circleStartRef.current.y, 2)
        );

        const circle = new Circle({
            left: circleStartRef.current.x,
            top: circleStartRef.current.y,
            radius: radius,
            stroke: layers.find(l => l.id === activeLayerId)?.color || 'black',
            strokeWidth: 2,
            fill: 'transparent',
            originX: 'center',
            originY: 'center'
        });
        (circle as any).layerId = activeLayerId;
        canvas.add(circle);

        // Reset
        circleStartRef.current = null;
        tempCircleRef.current = null;
        setIsDrawingCircle(false);

        canvas.renderAll();
        console.log('✅ Circle created');
    }
}, [activeLayerId, layers]);

// Circle preview on mouse move
useEffect(() => {
    if (!fabricCanvasRef.current || !isDrawingCircle) return;
    const canvas = fabricCanvasRef.current;

    const handleMouseMove = (opt: any) => {
        if (!circleStartRef.current || !tempCircleRef.current) return;
        const pointer = canvas.getPointer(opt.e);

        const radius = Math.sqrt(
            Math.pow(pointer.x - circleStartRef.current.x, 2) +
            Math.pow(pointer.y - circleStartRef.current.y, 2)
        );

        tempCircleRef.current.set({ radius });
        canvas.renderAll();
    };

    canvas.on('mouse:move', handleMouseMove);
    return () => {
        canvas.off('mouse:move', handleMouseMove);
    };
}, [isDrawingCircle]);

// ============================================================================
// STEP 4: Text Tool Handler
// ============================================================================

const handleTextClick = useCallback((pointer: Point) => {
    const canvas = fabricCanvasRef.current;
    if (!canvas) return;

    const text = new IText('テキスト', {
        left: pointer.x,
        top: pointer.y,
        fontSize: 16,
        fill: layers.find(l => l.id === activeLayerId)?.color || 'black'
    });
    (text as any).layerId = activeLayerId;

    canvas.add(text);
    canvas.setActiveObject(text);
    text.enterEditing();
    text.selectAll();

    canvas.renderAll();
    console.log('✅ Text created');
}, [activeLayerId, layers]);

// ============================================================================
// STEP 5: Copy/Paste/Delete Handlers
// ============================================================================

const handleCopy = useCallback(() => {
    const canvas = fabricCanvasRef.current;
    if (!canvas) return;

    const activeObject = canvas.getActiveObject();
    if (activeObject) {
        activeObject.clone((cloned: FabricObject) => {
            clipboardRef.current = cloned;
            console.log('✅ Copied to clipboard');
        });
    }
}, []);

const handlePaste = useCallback(() => {
    const canvas = fabricCanvasRef.current;
    if (!canvas || !clipboardRef.current) return;

    clipboardRef.current.clone((cloned: FabricObject) => {
        cloned.set({
            left: (cloned.left || 0) + 10,
            top: (cloned.top || 0) + 10
        });
        (cloned as any).layerId = activeLayerId;
        canvas.add(cloned);
        canvas.setActiveObject(cloned);
        canvas.renderAll();

        console.log('✅ Pasted from clipboard');
    });
}, [activeLayerId]);

const handleDelete = useCallback(() => {
    const canvas = fabricCanvasRef.current;
    if (!canvas) return;

    const activeObject = canvas.getActiveObject();
    if (activeObject) {
        canvas.remove(activeObject);
        canvas.renderAll();
        console.log('✅ Object deleted');
    }
}, []);

// Keyboard shortcuts
useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
        // Ignore if typing in text field
        if ((e.target as HTMLElement).tagName === 'INPUT' ||
            (e.target as HTMLElement).tagName === 'TEXTAREA') {
            return;
        }

        if (e.ctrlKey || e.metaKey) {
            if (e.key === 'c' || e.key === 'C') {
                e.preventDefault();
                handleCopy();
            } else if (e.key === 'v' || e.key === 'V') {
                e.preventDefault();
                handlePaste();
            }
        }

        // Delete key
        if (e.key === 'Delete' || e.key === 'Backspace') {
            e.preventDefault();
            handleDelete();
        }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => {
        window.removeEventListener('keydown', handleKeyDown);
    };
}, [handleCopy, handlePaste, handleDelete]);

// ============================================================================
// STEP 6: Integrate into Canvas Click Handler
// ============================================================================

// Modify existing canvas click handler to include new tools
const handleCanvasClick = (opt: any) => {
    const canvas = fabricCanvasRef.current;
    if (!canvas) return;

    const pointer = canvas.getPointer(opt.e);

    switch (tool) {
        case 'line':
            handleLineClick(pointer);
            break;
        case 'circle':
            handleCircleClick(pointer);
            break;
        case 'text':
            handleTextClick(pointer);
            break;
        // ... existing cases for rectangle, polygon, etc.
    }
};

// ============================================================================
// STEP 7: Add Toolbar Buttons (in JSX section)
// ============================================================================

/*
Add these buttons to the toolbar section (around line 1960):

<button
    onClick={() => setTool('line')}
    className={`p-2 rounded transition-colors ${
        tool === 'line' ? 'bg-blue-600 text-white' : 'bg-gray-100 hover:bg-gray-200'
    }`}
    title="線分ツール (2点指定)"
>
    <Minus className="w-5 h-5" />
</button>

<button
    onClick={() => setTool('circle')}
    className={`p-2 rounded transition-colors ${
        tool === 'circle' ? 'bg-blue-600 text-white' : 'bg-gray-100 hover:bg-gray-200'
    }`}
    title="円ツール (中心+半径)"
>
    <Circle className="w-5 h-5" />
</button>

<button
    onClick={() => setTool('text')}
    className={`p-2 rounded transition-colors ${
        tool === 'text' ? 'bg-blue-600 text-white' : 'bg-gray-100 hover:bg-gray-200'
    }`}
    title="テキストツール"
>
    <Type className="w-5 h-5" />
</button>

// Layer selector
<div className="flex gap-2 items-center mt-2">
    <label className="text-xs text-gray-600">レイヤー:</label>
    <select
        value={activeLayerId}
        onChange={(e) => setActiveLayerId(e.target.value)}
        className="px-2 py-1 border rounded text-sm"
    >
        {layers.map(layer => (
            <option key={layer.id} value={layer.id}>
                {layer.name}
            </option>
        ))}
    </select>
</div>
*/

// ============================================================================
// STEP 8: Import Required Icons
// ============================================================================

// Add to imports at top of file:
// import { ..., Minus, Circle as CircleIcon, Type } from 'lucide-react';
