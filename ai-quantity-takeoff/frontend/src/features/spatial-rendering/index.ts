/**
 * 📦 Spatial Rendering Feature Exports
 * @module features/spatial-rendering
 * @description FSD Layer: Features (ユーザーアクション)
 */

export { useSpatialRenderer } from './model/useSpatialRenderer';
export type {
    UseSpatialRendererOptions,
    UseSpatialRendererReturn,
} from './model/useSpatialRenderer';

// MemberTypeはtoolbarでも定義されているため、別名でエクスポート
export type { MemberType as SpatialMemberType } from './model/useSpatialRenderer';
