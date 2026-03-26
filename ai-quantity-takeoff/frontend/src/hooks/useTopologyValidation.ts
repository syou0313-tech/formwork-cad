import { useState, useEffect, useCallback, useRef } from 'react';
import { Canvas } from 'fabric';
import { validateTopology, ClashResult } from '../utils/GeometryEngine';
// FSD shared utilities
import { isCanvasAlive } from '../shared/lib/fabric';

// Simple debounce implementation
function debounce<T extends (...args: any[]) => void>(func: T, wait: number) {
    let timeout: NodeJS.Timeout | null = null;
    return (...args: Parameters<T>) => {
        if (timeout) clearTimeout(timeout);
        timeout = setTimeout(() => func(...args), wait);
    };
}

/**
 * Hook to manage real-time visual feedback for topology clashes.
 * @param fabricCanvas 
 * @param scale 
 */
export function useTopologyValidation(
    fabricCanvas: Canvas | null,
    scale: number = 1
) {
    const [clashes, setClashes] = useState<ClashResult[]>([]);

    // Use ref to keep the latest function for debounce without re-creating
    const validateRef = useRef(() => {
        if (!isCanvasAlive(fabricCanvas)) return;
        const objects = fabricCanvas.getObjects();
        const results = validateTopology(objects, scale);
        setClashes(results);

        if (results.length > 0) {
            console.warn('⚠️ Topology Clashes Detected:', results);
        }
    });

    // Update ref when dependencies change (so internal closure is fresh if needed)
    useEffect(() => {
        validateRef.current = () => {
            if (!isCanvasAlive(fabricCanvas)) return;
            // Ensure we check latest objects? fabricCanvas.getObjects() always returns current ref.
            const objects = fabricCanvas.getObjects();
            const results = validateTopology(objects, scale);
            setClashes(results);

            if (results.length > 0) {
                console.warn('⚠️ Topology Clashes Detected:', results);
            }
        };
    }, [fabricCanvas, scale]);

    const runValidation = useCallback(
        debounce(() => {
            validateRef.current();
        }, 500),
        [] // Create debounce once. It calls validateRef.current which is always fresh.
    );

    // Listen to canvas events
    useEffect(() => {
        if (!isCanvasAlive(fabricCanvas)) return;

        const handleUpdate = () => {
            runValidation();
        };

        // Bind events
        fabricCanvas.on('object:modified', handleUpdate);
        fabricCanvas.on('object:added', handleUpdate);
        fabricCanvas.on('object:removed', handleUpdate);

        // Run once on load
        handleUpdate();

        return () => {
            fabricCanvas.off('object:modified', handleUpdate);
            fabricCanvas.off('object:added', handleUpdate);
            fabricCanvas.off('object:removed', handleUpdate);
        };
    }, [fabricCanvas, runValidation]);

    return { clashes, runValidation };
}
