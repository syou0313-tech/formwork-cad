# 📘 Technical Stack Reference

**Project**: AI Quantity Takeoff - Canvas Editor
**Last Updated**: 2026-01-02

---

## Core Dependencies

| Library | Version | Purpose | Notes |
|---------|---------|---------|-------|
| **React** | 18.x | UI Framework | - |
| **Next.js** | 14.x | Framework | App Router |
| **TypeScript** | 5.x | Type Safety | Strict mode |
| **Zustand** | 4.x | State Management | Slices pattern |
| **Fabric.js** | 6.x | Canvas Rendering | **Imperative API** |
| **Three.js** | - | 3D Rendering | - |

---

## Fabric.js v6 Notes

### Breaking Changes from v5

- `fabric.Canvas` → `Canvas` (named export)
- `fabric.Rect` → `Rect` (named export)
- `dispose()` is now async
- `getElement()` throws on disposed canvas

### Safe Usage Pattern

```typescript
import { isCanvasAlive } from '@/shared/lib/fabric';

// Always check before operations
if (!isCanvasAlive(canvas)) return;
```

---

## Zustand v4 Patterns

### Slice Pattern (Required)

```typescript
// entities/canvas/model/canvasSlice.ts
import { StateCreator } from 'zustand';

export interface CanvasSlice {
    zoom: number;
    setZoom: (zoom: number) => void;
}

export const createCanvasSlice: StateCreator<CanvasSlice> = (set) => ({
    zoom: 1,
    setZoom: (zoom) => set({ zoom }),
});
```

### Transient Updates (Required for Canvas)

```typescript
// Subscribe without React re-render
useEffect(() => {
    const unsub = useAppStore.subscribe(
        (state) => state.zoom,
        (zoom) => {
            fabricRef.current?.setZoom(zoom);
            fabricRef.current?.requestRenderAll();
        }
    );
    return unsub;
}, []);
```

### Atomic Selectors (Required)

```typescript
// ✅ Good: Single value
const zoom = useAppStore(state => state.zoom);

// ❌ Bad: Entire store
const { zoom } = useAppStore(state => state);
```

---

## React 18 Considerations

### Strict Mode Double Mount

Canvas initialization must handle double mounting:

```typescript
useEffect(() => {
    let isMounted = true;
    
    const init = async () => {
        // ... init logic
        if (!isMounted) {
            await canvas.dispose();
            return;
        }
    };
    
    init();
    return () => { isMounted = false; };
}, []);
```

---

## Stale Closure Prevention

### useLatest Hook (Required)

```typescript
import { useLatest } from '@/shared/hooks';

const [tool, setTool] = useState('select');
const toolRef = useLatest(tool);

useEffect(() => {
    canvas.on('mouse:down', () => {
        // Always use ref.current in listeners
        console.log(toolRef.current);
    });
}, []);
```
