/**
 * 📦 Shared Module
 * 
 * FSD Sharedレイヤーのルートエクスポート。
 * 全ての共有ユーティリティ、フック、ライブラリをここからインポート可能。
 * 
 * @module shared
 * @description FSD Layer: Shared (Infrastructure)
 * 
 * @example
 * ```typescript
 * import { isCanvasAlive, useLatest } from '@/shared';
 * // または
 * import { useFabricCanvas } from '@/shared/lib/fabric';
 * ```
 */

// Fabric.js utilities
export * from './lib/fabric';

// Hooks
export * from './hooks';
