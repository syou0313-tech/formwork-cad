/**
 * 🎨 Canvas Slice
 * 
 * Canvasインスタンスとビューポート状態を管理するZustand Slice。
 * 
 * @module entities/canvas/model/canvasSlice
 * @description FSD Layer: Entities (データモデル)
 */

import { StateCreator } from 'zustand';
import { Canvas } from 'fabric';

/**
 * Canvas関連の状態型定義
 */
export interface CanvasSlice {
    // === Canvas Instance ===
    /** Fabric.js Canvasインスタンス（nullはまだ初期化されていない状態） */
    fabricCanvas: Canvas | null;
    /** Canvasインスタンスを設定 */
    setFabricCanvas: (canvas: Canvas | null) => void;

    // === Viewport State ===
    /** 現在のズームレベル */
    zoom: number;
    /** ズームレベルを設定 */
    setZoom: (zoom: number) => void;

    /** Fabric.jsのviewportTransform [a, b, c, d, e, f] */
    viewportTransform: number[];
    /** viewportTransformを設定 */
    setViewportTransform: (transform: number[]) => void;

    // === Scale ===
    /** ピクセル/メートル変換係数 */
    scale: number;
    /** スケールを設定 */
    setScale: (scale: number) => void;

    // === Canvas State Flags ===
    /** Canvasが読み込み完了したか */
    isCanvasReady: boolean;
    /** 読み込み状態を設定 */
    setCanvasReady: (ready: boolean) => void;
}

/**
 * Canvas Slice Creator
 * 
 * @description
 * このSliceは「インフラ部署」として、Canvasそのものの状態のみを管理。
 * ツールや選択状態は別のSliceで管理する（関心の分離）。
 */
export const createCanvasSlice: StateCreator<CanvasSlice> = (set) => ({
    // === Canvas Instance ===
    fabricCanvas: null,
    setFabricCanvas: (canvas) => set({
        fabricCanvas: canvas,
        isCanvasReady: canvas !== null
    }),

    // === Viewport State ===
    zoom: 1,
    setZoom: (zoom) => set({ zoom }),

    viewportTransform: [1, 0, 0, 1, 0, 0], // 単位行列
    setViewportTransform: (transform) => set({ viewportTransform: transform }),

    // === Scale ===
    scale: 100, // デフォルト: 100px = 1m
    setScale: (scale) => set({ scale }),

    // === Canvas State Flags ===
    isCanvasReady: false,
    setCanvasReady: (ready) => set({ isCanvasReady: ready }),
});

export default createCanvasSlice;
