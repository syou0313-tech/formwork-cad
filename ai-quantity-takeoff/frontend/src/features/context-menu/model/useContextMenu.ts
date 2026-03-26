/**
 * 📋 useContextMenu Hook
 * 
 * コンテキストメニュー管理
 * FabricCanvasから抽出されたコンテキストメニュー機能
 * 
 * @module features/context-menu/model/useContextMenu
 * @description FSD Layer: Features
 * 
 * 移行元: FabricCanvas.tsx の以下の関数
 * - handleContextMenu
 * - コンテキストメニューの状態管理
 */

import { useCallback, useState, useEffect, useRef } from 'react';
import { Canvas, Object as FabricObject } from 'fabric';
import { isCanvasAlive } from '@/shared/lib/fabric';

// ============================================================
// 型定義
// ============================================================

export interface ContextMenuState {
    visible: boolean;
    x: number;
    y: number;
    object: FabricObject | null;
}

export interface ContextMenuItem {
    id: string;
    label: string;
    icon?: string;
    disabled?: boolean;
    danger?: boolean;
    onClick: () => void;
}

export interface UseContextMenuOptions {
    /** Canvasインスタンスへの参照 */
    fabricRef: React.RefObject<Canvas | null>;
    /** コンテナへの参照（座標計算用） */
    containerRef: React.RefObject<HTMLDivElement | null>;
    /** メニュー項目 */
    menuItems?: ContextMenuItem[];
    /** メニュー表示時コールバック */
    onShow?: (object: FabricObject | null) => void;
    /** メニュー非表示時コールバック */
    onHide?: () => void;
}

export interface UseContextMenuReturn {
    /** メニュー状態 */
    menuState: ContextMenuState;
    /** メニューを表示 */
    showMenu: (e: MouseEvent, object: FabricObject | null) => void;
    /** メニューを非表示 */
    hideMenu: () => void;
    /** メニュー項目（動的生成用） */
    menuItems: ContextMenuItem[];
    /** メニュー項目を設定 */
    setMenuItems: (items: ContextMenuItem[]) => void;
}

// ============================================================
// フック実装
// ============================================================

export const useContextMenu = (options: UseContextMenuOptions): UseContextMenuReturn => {
    const { fabricRef, containerRef, menuItems: defaultMenuItems = [], onShow, onHide } = options;

    const [menuState, setMenuState] = useState<ContextMenuState>({
        visible: false,
        x: 0,
        y: 0,
        object: null,
    });
    const [menuItems, setMenuItems] = useState<ContextMenuItem[]>(defaultMenuItems);

    // ============================================================
    // メニュー表示
    // ============================================================
    const showMenu = useCallback((e: MouseEvent, object: FabricObject | null) => {
        e.preventDefault();
        e.stopPropagation();

        const container = containerRef.current;
        let x = e.clientX;
        let y = e.clientY;

        if (container) {
            const rect = container.getBoundingClientRect();
            x = e.clientX - rect.left;
            y = e.clientY - rect.top;
        }

        setMenuState({
            visible: true,
            x,
            y,
            object,
        });

        if (onShow) {
            onShow(object);
        }

        console.log('📋 [useContextMenu] Menu shown at:', { x, y });
    }, [containerRef, onShow]);

    // ============================================================
    // メニュー非表示
    // ============================================================
    const hideMenu = useCallback(() => {
        setMenuState(prev => ({
            ...prev,
            visible: false,
            object: null,
        }));

        if (onHide) {
            onHide();
        }
    }, [onHide]);

    // ============================================================
    // Canvas右クリックイベント登録
    // ============================================================
    useEffect(() => {
        const canvas = fabricRef.current;
        if (!isCanvasAlive(canvas)) return;

        const handleContextMenu = (opt: any) => {
            const pointer = canvas.getScenePoint(opt.e);
            const target = canvas.findTarget(opt.e);
            showMenu(opt.e, target || null);
        };

        canvas.on('mouse:down:before', (opt: any) => {
            if (opt.e.button === 2) {
                handleContextMenu(opt);
            }
        });

        // クリックでメニューを閉じる
        const handleClick = () => {
            if (menuState.visible) {
                hideMenu();
            }
        };

        document.addEventListener('click', handleClick);

        return () => {
            document.removeEventListener('click', handleClick);
        };
    }, [fabricRef, showMenu, hideMenu, menuState.visible]);

    // ============================================================
    // 右クリックのデフォルト動作を防止
    // ============================================================
    useEffect(() => {
        const container = containerRef.current;
        if (!container) return;

        const preventDefault = (e: MouseEvent) => {
            e.preventDefault();
        };

        container.addEventListener('contextmenu', preventDefault);

        return () => {
            container.removeEventListener('contextmenu', preventDefault);
        };
    }, [containerRef]);

    return {
        menuState,
        showMenu,
        hideMenu,
        menuItems,
        setMenuItems,
    };
};

export default useContextMenu;
