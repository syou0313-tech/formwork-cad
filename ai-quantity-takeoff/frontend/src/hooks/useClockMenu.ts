/**
 * useClockMenu - クロックメニュー状態管理フック
 * 
 * CADコンテキストに応じたコマンド配置を動的に切り替え
 */

import { useCallback, useMemo } from 'react';
import { ClockMenuConfig, ClockCommand, DEFAULT_CLOCK_COMMANDS } from '@/components/RadialMenu';

// コンテキスト型をエクスポート
export type ClockMenuContext =
    | 'none'           // 何も選択していない
    | 'single_object'  // 単一オブジェクト選択
    | 'multi_object'   // 複数オブジェクト選択
    | 'drawing'        // 描画中
    | 'column'         // 柱選択
    | 'beam'           // 梁選択
    | 'wall'           // 壁選択
    | 'slab';          // スラブ選択

// 後方互換性のためエイリアス
export type CADContext = ClockMenuContext;

// コンテキスト別のコマンド配置
const CONTEXT_COMMANDS: Record<ClockMenuContext, Partial<ClockMenuConfig>> = {
    none: {
        h12: { id: 'zoom_all', label: '全体表示', icon: '🏠', enabled: true },
        h1: { id: 'paste', label: '貼り付け', icon: '📋', enabled: true },
        h2: { id: 'undo', label: '元に戻す', icon: '↩️', enabled: true },
        h3: { id: 'zoom_in', label: '拡大', icon: '🔍', enabled: true },
        h6: { id: 'redo', label: 'やり直し', icon: '↪️', enabled: true },
        h9: { id: 'zoom_out', label: '縮小', icon: '🔎', enabled: true },
        h10: { id: 'zoom_prev', label: '前倍率', icon: '⏪', enabled: true },
    },
    single_object: {
        h12: { id: 'delete', label: '削除', icon: '🗑️', enabled: true },
        h1: { id: 'copy', label: '複写', icon: '📋', enabled: true },
        h2: { id: 'move', label: '移動', icon: '↗️', enabled: true },
        h3: { id: 'scale', label: '拡大縮小', icon: '📐', enabled: true },
        h4: { id: 'rotate', label: '回転', icon: '🔄', enabled: true },
        h5: { id: 'mirror', label: '鏡像', icon: '🪞', enabled: true },
        h6: { id: 'properties', label: 'プロパティ', icon: '⚙️', enabled: true },
        h7: { id: 'measure', label: '計測', icon: '📏', enabled: true },
        h8: { id: 'offset', label: 'オフセット', icon: '↔️', enabled: true },
        h9: { id: 'array', label: '配列複写', icon: '⊞', enabled: true },
        h10: { id: 'trim', label: 'トリム', icon: '✂️', enabled: true },
        h11: { id: 'cancel', label: 'キャンセル', icon: '❌', enabled: true },
    },
    multi_object: {
        h12: { id: 'delete_all', label: '一括削除', icon: '🗑️', enabled: true },
        h1: { id: 'copy', label: '一括複写', icon: '📋', enabled: true },
        h2: { id: 'move', label: '一括移動', icon: '↗️', enabled: true },
        h3: { id: 'group', label: 'グループ化', icon: '🔗', enabled: true },
        h6: { id: 'properties', label: 'プロパティ', icon: '⚙️', enabled: true },
        h9: { id: 'ungroup', label: 'グループ解除', icon: '🔓', enabled: true },
        h11: { id: 'cancel', label: '選択解除', icon: '❌', enabled: true },
    },
    drawing: {
        h12: { id: 'finish', label: '確定', icon: '✅', enabled: true },
        h3: { id: 'ortho_toggle', label: '直交ON/OFF', icon: '📐', enabled: true },
        h6: { id: 'snap_toggle', label: 'スナップON/OFF', icon: '🎯', enabled: true },
        h9: { id: 'undo_point', label: '1点戻る', icon: '↩️', enabled: true },
        h11: { id: 'cancel', label: 'キャンセル', icon: '❌', enabled: true },
    },
    column: {
        h12: { id: 'delete', label: '削除', icon: '🗑️', enabled: true },
        h1: { id: 'copy', label: '複写', icon: '📋', enabled: true },
        h2: { id: 'move', label: '移動', icon: '↗️', enabled: true },
        h3: { id: 'edit_size', label: '寸法編集', icon: '📏', enabled: true },
        h4: { id: 'rotate', label: '回転', icon: '🔄', enabled: true },
        h5: { id: 'array_copy', label: '配列複写', icon: '⊞', enabled: true },
        h6: { id: 'confirm', label: '確定', icon: '✅', enabled: true },
        h9: { id: 'to_ai', label: 'AI候補へ', icon: '🤖', enabled: true },
        h11: { id: 'cancel', label: 'キャンセル', icon: '❌', enabled: true },
    },
    beam: {
        h12: { id: 'delete', label: '削除', icon: '🗑️', enabled: true },
        h1: { id: 'copy', label: '複写', icon: '📋', enabled: true },
        h2: { id: 'extend', label: '延長', icon: '↔️', enabled: true },
        h3: { id: 'edit_size', label: '寸法編集', icon: '📏', enabled: true },
        h5: { id: 'split', label: '分割', icon: '✂️', enabled: true },
        h6: { id: 'confirm', label: '確定', icon: '✅', enabled: true },
        h9: { id: 'to_ai', label: 'AI候補へ', icon: '🤖', enabled: true },
        h11: { id: 'cancel', label: 'キャンセル', icon: '❌', enabled: true },
    },
    wall: {
        h12: { id: 'delete', label: '削除', icon: '🗑️', enabled: true },
        h1: { id: 'copy', label: '複写', icon: '📋', enabled: true },
        h2: { id: 'extend', label: '延長', icon: '↔️', enabled: true },
        h3: { id: 'edit_thickness', label: '厚さ編集', icon: '📏', enabled: true },
        h4: { id: 'add_opening', label: '開口追加', icon: '🚪', enabled: true },
        h5: { id: 'split', label: '分割', icon: '✂️', enabled: true },
        h6: { id: 'confirm', label: '確定', icon: '✅', enabled: true },
        h9: { id: 'to_ai', label: 'AI候補へ', icon: '🤖', enabled: true },
        h11: { id: 'cancel', label: 'キャンセル', icon: '❌', enabled: true },
    },
    slab: {
        h12: { id: 'delete', label: '削除', icon: '🗑️', enabled: true },
        h1: { id: 'copy', label: '複写', icon: '📋', enabled: true },
        h3: { id: 'edit_thickness', label: '厚さ編集', icon: '📏', enabled: true },
        h4: { id: 'add_opening', label: '開口追加', icon: '🕳️', enabled: true },
        h5: { id: 'edit_shape', label: '形状編集', icon: '✏️', enabled: true },
        h6: { id: 'confirm', label: '確定', icon: '✅', enabled: true },
        h9: { id: 'to_ai', label: 'AI候補へ', icon: '🤖', enabled: true },
        h11: { id: 'cancel', label: 'キャンセル', icon: '❌', enabled: true },
    },
};

export interface UseClockMenuReturn {
    /** 現在のメニュー設定 */
    menuConfig: ClockMenuConfig;
    /** コマンドを処理 */
    handleCommand: (commandId: string) => void;
}

/**
 * クロックメニューの状態管理フック
 * @param context - 現在のCADコンテキスト
 */
export function useClockMenu(context: ClockMenuContext = 'none'): UseClockMenuReturn {
    // コンテキストに基づいたメニュー設定を取得
    const menuConfig = useMemo((): ClockMenuConfig => {
        const contextCommands = CONTEXT_COMMANDS[context] || {};
        return {
            ...DEFAULT_CLOCK_COMMANDS,
            ...contextCommands,
        };
    }, [context]);

    // コマンドハンドラ（呼び出し元でオーバーライド可能）
    const handleCommand = useCallback((commandId: string) => {
        console.log(`🕐 Clock command: ${commandId} (context: ${context})`);
    }, [context]);

    return {
        menuConfig,
        handleCommand,
    };
}

export default useClockMenu;
