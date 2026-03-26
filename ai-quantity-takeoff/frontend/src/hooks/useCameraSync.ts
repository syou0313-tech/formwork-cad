/**
 * カメラ同期カスタムフック
 * Fabric.jsのズーム・パン操作をThree.jsカメラに同期
 */

import type { Canvas } from 'fabric';
import { useEffect, useRef } from 'react';
import { OrthographicCamera } from 'three';
import { getFabricZoom, getFabricPan } from '@/utils/fabricThreeTransform';

export interface UseCameraSyncProps {
    fabricCanvas: Canvas | null;
    threeCamera: OrthographicCamera | null;
    enabled?: boolean;
}

/**
 * Fabric.jsのビューポート変更をThree.jsカメラに同期
 */
export function useCameraSync({
    fabricCanvas,
    threeCamera,
    enabled = true
}: UseCameraSyncProps) {
    const animationFrameRef = useRef<number>();

    useEffect(() => {
        if (!enabled || !fabricCanvas || !threeCamera) {
            return;
        }

        // Fabric.jsのビューポート変更を監視
        const syncCamera = () => {
            const viewportTransform = fabricCanvas.viewportTransform;
            if (!viewportTransform) return;

            // ズーム同期
            const zoom = getFabricZoom(viewportTransform);
            threeCamera.zoom = zoom;

            // パン同期（カメラを逆方向に移動）
            const pan = getFabricPan(viewportTransform, zoom);
            threeCamera.position.x = pan.x;
            threeCamera.position.z = pan.y;  // Fabric.jsのY → Three.jsのZ

            // カメラの投影行列を更新
            threeCamera.updateProjectionMatrix();
        };

        // Fabric.jsのイベントリスナーを登録
        const handleViewportChange = () => {
            // アニメーションフレームで同期（パフォーマンス最適化）
            if (animationFrameRef.current) {
                cancelAnimationFrame(animationFrameRef.current);
            }
            animationFrameRef.current = requestAnimationFrame(syncCamera);
        };

        // Fabric.jsのズーム・パンイベントを監視
        fabricCanvas.on('mouse:wheel', handleViewportChange);
        fabricCanvas.on('mouse:move', handleViewportChange);

        // 初期同期
        syncCamera();

        // クリーンアップ
        return () => {
            fabricCanvas.off('mouse:wheel', handleViewportChange);
            fabricCanvas.off('mouse:move', handleViewportChange);
            if (animationFrameRef.current) {
                cancelAnimationFrame(animationFrameRef.current);
            }
        };
    }, [fabricCanvas, threeCamera, enabled]);
}
