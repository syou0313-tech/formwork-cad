/**
 * 🎨 Fabric.js Shared Utilities
 * 
 * Fabric.js関連のインフラ機能をエクスポートするバレルファイル。
 * 
 * @module shared/lib/fabric
 * @description FSD Layer: Shared (Infrastructure)
 */

// Canvas生存確認ユーティリティ
export { isCanvasAlive, safeCanvasOp } from './isCanvasAlive';

// Canvasライフサイクル管理フック
export { useFabricCanvas } from './useFabricCanvas';
export type { UseFabricCanvasOptions, UseFabricCanvasReturn } from './useFabricCanvas';

// ============================================================
// 🚀 パフォーマンス最適化フック（レポート第5-6章準拠）
// ============================================================

// イベントスロットリング（第5章5.2準拠）
export { useThrottledEvent } from './useThrottledEvent';
export type { UseThrottledEventOptions, ThrottledEventOptions } from './useThrottledEvent';

// レンダリングループ（第6章6.4準拠）
export { useRenderLoop } from './useRenderLoop';
export type { UseRenderLoopOptions, UseRenderLoopReturn } from './useRenderLoop';

// オブジェクトキャッシング（第6章6.2準拠）
export { useObjectCaching } from './useObjectCaching';
export type { UseObjectCachingOptions, UseObjectCachingReturn, CachingStrategy } from './useObjectCaching';

// Canvas仮想化（第6章6.3準拠）
export { useCanvasVirtualization } from './useCanvasVirtualization';
export type { UseCanvasVirtualizationOptions, UseCanvasVirtualizationReturn, VirtualizationConfig } from './useCanvasVirtualization';
