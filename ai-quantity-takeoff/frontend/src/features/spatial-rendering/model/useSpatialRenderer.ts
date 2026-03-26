/**
 * 🏗️ useSpatialRenderer Hook
 * 
 * 空間オブジェクト（柱・梁・壁・床）のCanvas描画を管理。
 * FSD原則に基づき、描画ロジックの実体は `services/spatialObjectRenderer` に委譲し、
 * このフックはCanvasライフサイクルと更新管理（Transient Updates）に集中する。
 * 
 * @module features/spatial-rendering/model/useSpatialRenderer
 * @description FSD Layer: Features (ユーザーアクション)
 */

import { useCallback, useRef } from 'react';
import { Canvas, FabricObject, FabricText as Text } from 'fabric';
import { isCanvasAlive } from '@/shared/lib/fabric';
import type { Object3D, Column3D, Beam3D, Wall3D, Slab3D, Stair3D } from '../../../types/3d';
import {
    renderColumn,
    renderBeam,
    renderWall,
    renderSlab,
    renderStair,
    createSmartLabel,
    type RenderOptions
} from '../../../services/spatialObjectRenderer';

// MemberTypeの定義（互換性のため維持、または3d.tsから利用）
export type MemberType = 'column' | 'beam' | 'wall' | 'slab' | 'stair';

export interface UseSpatialRendererOptions {
    /** Canvasインスタンスへの参照 */
    fabricRef: React.RefObject<Canvas | null>;
    /** AI表示の不透明度 */
    aiOpacity?: number;
    /** ラベル表示モード */
    labelMode?: 'none' | 'hover' | 'always';
    /** ラベル内容 */
    labelContent?: 'name' | 'dimensions' | 'area';
    /** 現在のツール (select等でselectableを制御するため) */
    tool?: string;
    /** オブジェクト追加時のコールバック */
    onObjectAdded?: (id: string, type: MemberType) => void;
}

export interface UseSpatialRendererReturn {
    /** 単一オブジェクトを描画 */
    renderObject: (obj: Object3D) => void;
    /** 複数オブジェクトを一括描画 */
    renderObjects: (objects: Object3D[]) => void;
    /** IDでオブジェクトを削除 */
    removeById: (id: string) => void;
    /** 全空間オブジェクトをクリア */
    clearAll: () => void;
    /** オブジェクトの色を更新 */
    updateColor: (id: string, color: string) => void;
    /** ラベル表示設定を更新して再描画 */
    updateLabelSettings: (mode: 'none' | 'hover' | 'always', content: 'name' | 'dimensions' | 'area') => void;
    /** ラベルオブジェクトのMapへの参照 (デバッグ/高度な操作用) */
    labelMapRef: React.MutableRefObject<Map<string, Text>>;
}

/**
 * 空間オブジェクト描画管理フック
 */
export const useSpatialRenderer = (
    options: UseSpatialRendererOptions
): UseSpatialRendererReturn => {
    const {
        fabricRef,
        aiOpacity = 0.7,
        labelMode = 'hover',
        labelContent = 'name',
        tool = 'select',
        onObjectAdded,
    } = options;

    // オプションのRef保持（イベントハンドラ内での参照用）
    const optionsRef = useRef({ aiOpacity, labelMode, labelContent, tool, onObjectAdded });
    // props変更時にRefを更新
    optionsRef.current = { aiOpacity, labelMode, labelContent, tool, onObjectAdded };

    // ラベル管理用Map
    const labelMapRef = useRef<Map<string, Text>>(new Map());

    // 単一オブジェクト描画
    const renderObject = useCallback((obj: Object3D) => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        const currentOptions: RenderOptions = {
            aiOpacity: optionsRef.current.aiOpacity,
            labelMode: optionsRef.current.labelMode,
            labelContent: optionsRef.current.labelContent,
            tool: optionsRef.current.tool
        };

        // 既存オブジェクト削除
        const existingObjs = canvas.getObjects().filter(o => (o as any).spatialObjectId === obj.id);
        existingObjs.forEach(o => canvas.remove(o));

        // 既存ラベル削除
        if (labelMapRef.current.has(obj.id)) {
            const label = labelMapRef.current.get(obj.id);
            if (label) canvas.remove(label);
            labelMapRef.current.delete(obj.id);
        }

        let fabricObj: FabricObject | null = null;

        // タイプ別描画ロジック（Service層へ委譲）
        switch (obj.type) {
            case 'column':
                fabricObj = renderColumn(canvas, obj as Column3D, currentOptions);
                break;
            case 'beam':
                fabricObj = renderBeam(canvas, obj as Beam3D, currentOptions);
                break;
            case 'wall':
                fabricObj = renderWall(canvas, obj as Wall3D, currentOptions);
                break;
            case 'slab':
                fabricObj = renderSlab(canvas, obj as Slab3D, currentOptions);
                break;
            case 'stair':
                fabricObj = renderStair(canvas, obj as Stair3D, currentOptions);
                break;
        }

        if (fabricObj) {
            // 共通プロパティの再設定（念のため）
            fabricObj.set({
                'isSpatialObject': true,
                'spatialObjectId': obj.id,
                'spatialObjectType': obj.type,
                'memberType': obj.type, // 後方互換性
                'elementData': obj,
            } as any);

            canvas.add(fabricObj);

            // スマートラベル生成
            const label = createSmartLabel(obj, fabricObj, currentOptions);
            if (label) {
                canvas.add(label);
                labelMapRef.current.set(obj.id, label);
            }

            if (optionsRef.current.onObjectAdded) {
                optionsRef.current.onObjectAdded(obj.id, obj.type as MemberType);
            }
        }

    }, [fabricRef]);

    // 一括描画
    const renderObjects = useCallback((objects: Object3D[]) => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        console.log(`🎨 useSpatialRenderer: Rendering ${objects.length} objects...`);

        // レンダリング一時停止
        canvas.renderOnAddRemove = false;

        // 全クリア（空間オブジェクトのみ）
        const spatialObjs = canvas.getObjects().filter(o => (o as any).isSpatialObject);
        spatialObjs.forEach(o => canvas.remove(o));

        // ラベルクリア
        labelMapRef.current.forEach(l => canvas.remove(l));
        labelMapRef.current.clear();

        // 描画順序のためにソート（Slab -> Wall -> Beam -> Column）
        // ※ Service層のsortSpatialObjectsを使っても良いが、ここでは単純にループ
        // 本当は Service層の sort を使うべきだが、importが増えるので一旦個別に描画呼び出し
        // spatialObjectRenderer自体がソート機能を持っているので、それを活用する手もあるが
        // ここでは renderObject をループで呼ぶ形にする。
        // ただし、重ね順制御が必要。
        // 簡易実装: ここでソートしてからループ
        const DRAW_ORDER: Record<string, number> = { 'slab': 1, 'stair': 2, 'wall': 3, 'beam': 4, 'column': 5 };
        const sorted = [...objects].sort((a, b) => (DRAW_ORDER[a.type] || 0) - (DRAW_ORDER[b.type] || 0));

        sorted.forEach(obj => renderObject(obj));

        canvas.renderOnAddRemove = true;
        canvas.requestRenderAll();

        console.log(`✅ useSpatialRenderer: Render complete.`);
    }, [fabricRef, renderObject]);

    // ID削除
    const removeById = useCallback((id: string) => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        const objects = canvas.getObjects().filter(o => (o as any).spatialObjectId === id);
        objects.forEach(o => canvas.remove(o));

        if (labelMapRef.current.has(id)) {
            const label = labelMapRef.current.get(id);
            if (label) canvas.remove(label);
            labelMapRef.current.delete(id);
        }

        canvas.requestRenderAll();
    }, [fabricRef]);

    // 全クリア
    const clearAll = useCallback(() => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        const objects = canvas.getObjects().filter(o => (o as any).isSpatialObject);
        objects.forEach(o => canvas.remove(o));

        labelMapRef.current.forEach(l => canvas.remove(l));
        labelMapRef.current.clear();

        canvas.requestRenderAll();
    }, [fabricRef]);

    // 色更新
    const updateColor = useCallback((id: string, color: string) => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        const obj = canvas.getObjects().find(o => (o as any).spatialObjectId === id);
        if (obj) {
            obj.set('fill', color);
            canvas.requestRenderAll();
        }
    }, [fabricRef]);

    // ラベル設定更新
    const updateLabelSettings = useCallback((mode: 'none' | 'hover' | 'always', content: 'name' | 'dimensions' | 'area') => {
        optionsRef.current.labelMode = mode;
        optionsRef.current.labelContent = content;

        // 既存の全オブジェクトに対して再描画が必要だが、
        // 簡易的にはラベルの表示/非表示の切り替えだけで対応できるか？
        // contentが変わる場合は再生成が必要。
        // ここでは「全再描画」を行いたいが、objectsの参照を持っていない。
        // なので、renderObjectsを呼び出す責務は呼び出し元（FabricCanvas）にある場合が多い。
        // あるいは、canvas内のオブジェクトからデータを復元して再描画するか。
        // 今回は「設定を更新した」ことだけを行い、実際の再描画は親コンポーネントが props 更新でトリガーすることを期待するか、
        // あるいは可視性のトグルだけここで行うか。

        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        if (mode === 'none') {
            labelMapRef.current.forEach(l => l.set('visible', false));
        } else if (mode === 'always') {
            labelMapRef.current.forEach(l => l.set('visible', true));
        }
        // 'hover'の場合はイベントハンドラで制御されるが、ここでは初期状態を設定

        canvas.requestRenderAll();
    }, [fabricRef]);

    return {
        renderObject,
        renderObjects,
        removeById,
        clearAll,
        updateColor,
        updateLabelSettings,
        labelMapRef
    };
};

export default useSpatialRenderer;
