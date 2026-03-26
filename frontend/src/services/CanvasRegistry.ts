/**
 * キャンバスレジストリ
 * Fabric.jsとThree.jsのインスタンスを一元管理
 * React Strict Mode対応（dispose管理）
 */

import type { Canvas as FabricCanvas } from 'fabric';
import type { WebGLRenderer, Scene, Camera } from 'three';

interface ThreeInstances {
    renderer: WebGLRenderer;
    scene: Scene;
    camera: Camera;
}

class CanvasRegistryClass {
    private fabricCanvas: FabricCanvas | null = null;
    private threeInstances: ThreeInstances | null = null;
    private isDisposing = false;

    /**
     * Fabric.jsキャンバスを登録
     */
    setFabricCanvas(canvas: FabricCanvas): void {
        // 既存のキャンバスがあれば先に破棄
        if (this.fabricCanvas && !this.isDisposing) {
            this.disposeFabric();
        }
        this.fabricCanvas = canvas;
    }

    /**
     * Fabric.jsキャンバスを取得
     */
    getFabricCanvas(): FabricCanvas | null {
        return this.fabricCanvas;
    }

    /**
     * Three.jsインスタンスを登録
     */
    setThreeInstances(instances: ThreeInstances): void {
        // 既存のインスタンスがあれば先に破棄
        if (this.threeInstances && !this.isDisposing) {
            this.disposeThree();
        }
        this.threeInstances = instances;
    }

    /**
     * Three.jsインスタンスを取得
     */
    getThreeInstances(): ThreeInstances | null {
        return this.threeInstances;
    }

    /**
     * Fabric.jsキャンバスを破棄
     */
    disposeFabric(): void {
        if (!this.fabricCanvas) return;

        this.isDisposing = true;
        try {
            // Fabric.js v6のdispose()は非同期
            this.fabricCanvas.dispose();
        } catch (e) {
            console.error('Error disposing Fabric canvas:', e);
        }
        this.fabricCanvas = null;
        this.isDisposing = false;
    }

    /**
     * Three.jsインスタンスを破棄
     */
    disposeThree(): void {
        if (!this.threeInstances) return;

        this.isDisposing = true;
        try {
            const { renderer, scene } = this.threeInstances;

            // シーン内のオブジェクトを破棄
            scene.traverse((object) => {
                if ('geometry' in object && object.geometry) {
                    (object.geometry as { dispose: () => void }).dispose();
                }
                if ('material' in object && object.material) {
                    const material = object.material as { dispose: () => void } | Array<{ dispose: () => void }>;
                    if (Array.isArray(material)) {
                        material.forEach(m => m.dispose());
                    } else {
                        material.dispose();
                    }
                }
            });

            // レンダラーを破棄
            renderer.dispose();
        } catch (e) {
            console.error('Error disposing Three.js instances:', e);
        }
        this.threeInstances = null;
        this.isDisposing = false;
    }

    /**
     * 全てのインスタンスを破棄
     */
    disposeAll(): void {
        this.disposeFabric();
        this.disposeThree();
    }

    /**
     * 登録状態を確認
     */
    hasCanvas(): boolean {
        return this.fabricCanvas !== null || this.threeInstances !== null;
    }
}

// シングルトンインスタンス
export const CanvasRegistry = new CanvasRegistryClass();
