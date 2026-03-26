/**
 * 📦 Canvas Entity Exports
 * @module entities/canvas
 * @description FSD Layer: Entities
 */

// State Slice
export { createCanvasSlice } from './model/canvasSlice';
export type { CanvasSlice } from './model/canvasSlice';

// Lifecycle Hook
export { useCanvasLifecycle } from './model/useCanvasLifecycle';
export type { CanvasLifecycleOptions, CanvasLifecycleReturn } from './model/useCanvasLifecycle';
