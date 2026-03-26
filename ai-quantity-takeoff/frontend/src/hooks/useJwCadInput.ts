/**
 * JW_CAD Input Hook - 完全実装版
 * 状態機械による厳密なマウス・キーボード管理
 * 
 * 機能:
 * - 右クリック: スナップ点読取（赤い□マーカー表示）
 * - 左クリック: 自由点/グリッド点
 * - コマンドモード: Z+A（全体表示）, Z+P（前倍率）, Z+W（窓拡大）
 * - ジェスチャー: 左+右同時押しドラッグ
 */

import { useState, useCallback, useRef, useEffect } from 'react';

export type GestureType = 'ZOOM_ALL' | 'ZOOM_WIN' | 'ZOOM_OUT' | 'ZOOM_PREV' | 'NONE';
export type ClickType = 'LEFT_FREE' | 'LEFT_GRID' | 'RIGHT_SNAP' | 'NONE';
export type CommandMode = 'ZOOM' | 'NONE';

// グローバル型定義
declare global {
    interface WindowEventMap {
        'jwcad:gesture': CustomEvent<{ type: GestureType; start: Point; end: Point }>;
        'jwcad:click': CustomEvent<{ type: ClickType; position: Point; snapPoint?: Point }>;
        'jwcad:command': CustomEvent<{ mode: CommandMode; key: string }>;
    }
}

interface Point {
    x: number;
    y: number;
}

interface MouseState {
    leftDown: boolean;
    rightDown: boolean;
    leftDownTime: number | null;
    rightDownTime: number | null;
    leftDownPos: Point | null;
    rightDownPos: Point | null;
    isChord: boolean; // 両ボタン同時押し
    isDragging: boolean;
    currentPos: Point | null;
}

interface KeyboardState {
    commandMode: CommandMode;
    lastKey: string | null;
    lastKeyTime: number | null;
}

const CHORD_THRESHOLD = 150; // ミリ秒
const GESTURE_MIN_DISTANCE = 20; // ピクセル
const COMMAND_TIMEOUT = 1000; // コマンド入力のタイムアウト（ミリ秒）

export function useJwCadInput() {
    const [mouseState, setMouseState] = useState<MouseState>({
        leftDown: false,
        rightDown: false,
        leftDownTime: null,
        rightDownTime: null,
        leftDownPos: null,
        rightDownPos: null,
        isChord: false,
        isDragging: false,
        currentPos: null,
    });

    const [keyboardState, setKeyboardState] = useState<KeyboardState>({
        commandMode: 'NONE',
        lastKey: null,
        lastKeyTime: null,
    });

    const gestureStartRef = useRef<Point | null>(null);
    const snapPointRef = useRef<Point | null>(null);

    /**
     * ジェスチャーの方向を判定（JW_CAD仕様）
     * 右上 → 全体表示 (ZOOM_ALL)
     * 右下 → 範囲拡大 (ZOOM_WIN)
     * 左上 → 縮小 (ZOOM_OUT)
     * 左下 → 前倍率 (ZOOM_PREV)
     */
    const analyzeGesture = useCallback((start: Point, end: Point): GestureType => {
        const dx = end.x - start.x;
        const dy = end.y - start.y;
        const distance = Math.sqrt(dx * dx + dy * dy);

        if (distance < GESTURE_MIN_DISTANCE) return 'NONE';

        if (dx > 0 && dy < 0) return 'ZOOM_ALL';
        if (dx > 0 && dy > 0) return 'ZOOM_WIN';
        if (dx < 0 && dy < 0) return 'ZOOM_OUT';
        if (dx < 0 && dy > 0) return 'ZOOM_PREV';

        return 'NONE';
    }, []);

    /**
     * キーボードハンドラー（コマンドモード）
     */
    const handleKeyDown = useCallback((e: KeyboardEvent) => {
        const now = Date.now();
        const key = e.key.toUpperCase();

        setKeyboardState(prev => {
            const newState = { ...prev };

            // コマンドモードのタイムアウトチェック
            if (prev.lastKeyTime && (now - prev.lastKeyTime) > COMMAND_TIMEOUT) {
                newState.commandMode = 'NONE';
                newState.lastKey = null;
            }

            // Z キーでズームモード開始
            if (key === 'Z' && prev.commandMode === 'NONE') {
                newState.commandMode = 'ZOOM';
                newState.lastKey = 'Z';
                newState.lastKeyTime = now;
                return newState;
            }

            // ズームモード中のコマンド
            if (prev.commandMode === 'ZOOM') {
                let gesture: GestureType = 'NONE';

                if (key === 'A') gesture = 'ZOOM_ALL';
                else if (key === 'P') gesture = 'ZOOM_PREV';
                else if (key === 'W') gesture = 'ZOOM_WIN';
                else if (key === 'O') gesture = 'ZOOM_OUT';

                if (gesture !== 'NONE') {
                    // コマンドイベントを発火
                    window.dispatchEvent(new CustomEvent('jwcad:command', {
                        detail: { mode: 'ZOOM', key }
                    }));

                    // ジェスチャーイベントも発火（互換性のため）
                    window.dispatchEvent(new CustomEvent('jwcad:gesture', {
                        detail: {
                            type: gesture,
                            start: { x: 0, y: 0 },
                            end: { x: 0, y: 0 }
                        }
                    }));

                    // コマンドモードをリセット
                    newState.commandMode = 'NONE';
                    newState.lastKey = null;
                    newState.lastKeyTime = null;
                }
            }

            return newState;
        });
    }, []);

    /**
     * マウスダウンハンドラー
     */
    const handleMouseDown = useCallback((e: MouseEvent) => {
        const now = Date.now();
        const pos = { x: e.clientX, y: e.clientY };

        setMouseState(prev => {
            const newState = { ...prev, currentPos: pos };

            if (e.button === 0) { // 左ボタン
                newState.leftDown = true;
                newState.leftDownTime = now;
                newState.leftDownPos = pos;

                // 右ボタンが既に押されている場合、コード検出
                if (prev.rightDown && prev.rightDownTime && (now - prev.rightDownTime) < CHORD_THRESHOLD) {
                    newState.isChord = true;
                    gestureStartRef.current = pos;
                }
            } else if (e.button === 2) { // 右ボタン
                newState.rightDown = true;
                newState.rightDownTime = now;
                newState.rightDownPos = pos;

                // 左ボタンが既に押されている場合、コード検出
                if (prev.leftDown && prev.leftDownTime && (now - prev.leftDownTime) < CHORD_THRESHOLD) {
                    newState.isChord = true;
                    gestureStartRef.current = pos;
                }
            }

            return newState;
        });
    }, []);

    /**
     * マウスムーブハンドラー
     */
    const handleMouseMove = useCallback((e: MouseEvent) => {
        const pos = { x: e.clientX, y: e.clientY };

        setMouseState(prev => {
            const newState = { ...prev, currentPos: pos };

            if (prev.isChord && gestureStartRef.current) {
                newState.isDragging = true;
            }

            return newState;
        });
    }, []);

    /**
     * マウスアップハンドラー
     */
    const handleMouseUp = useCallback((e: MouseEvent) => {
        const pos = { x: e.clientX, y: e.clientY };

        setMouseState(prev => {
            const newState = { ...prev };

            // ジェスチャー判定
            let gesture: GestureType = 'NONE';
            if (prev.isChord && gestureStartRef.current && prev.isDragging) {
                gesture = analyzeGesture(gestureStartRef.current, pos);
            }

            // クリック判定（ジェスチャーでない場合）
            let clickType: ClickType = 'NONE';
            if (!prev.isChord && !prev.isDragging) {
                if (e.button === 0 && prev.leftDown) {
                    // 左クリック = 自由点/グリッド点
                    clickType = 'LEFT_FREE'; // グリッド判定は呼び出し側で実施
                } else if (e.button === 2 && prev.rightDown) {
                    // 右クリック = スナップ点読取
                    clickType = 'RIGHT_SNAP';
                }
            }

            if (e.button === 0) {
                newState.leftDown = false;
                newState.leftDownTime = null;
                newState.leftDownPos = null;
            } else if (e.button === 2) {
                newState.rightDown = false;
                newState.rightDownTime = null;
                newState.rightDownPos = null;
            }

            // 両方のボタンが離されたらコードモード解除
            if (!newState.leftDown && !newState.rightDown) {
                const startPos = gestureStartRef.current;
                newState.isChord = false;
                newState.isDragging = false;
                gestureStartRef.current = null;

                // ジェスチャーイベントを発火
                if (gesture !== 'NONE' && startPos) {
                    window.dispatchEvent(new CustomEvent('jwcad:gesture', {
                        detail: {
                            type: gesture,
                            start: startPos,
                            end: pos
                        }
                    }));
                }

                // クリックイベントを発火
                if (clickType !== 'NONE') {
                    window.dispatchEvent(new CustomEvent('jwcad:click', {
                        detail: {
                            type: clickType,
                            position: pos,
                            snapPoint: snapPointRef.current || undefined
                        }
                    }));
                }
            }

            return newState;
        });
    }, [analyzeGesture]);

    /**
     * グローバルイベントリスナーの登録
     */
    useEffect(() => {
        window.addEventListener('mousedown', handleMouseDown, { capture: true });
        window.addEventListener('mousemove', handleMouseMove, { capture: true });
        window.addEventListener('mouseup', handleMouseUp, { capture: true });
        window.addEventListener('keydown', handleKeyDown, { capture: true });

        return () => {
            window.removeEventListener('mousedown', handleMouseDown, { capture: true });
            window.removeEventListener('mousemove', handleMouseMove, { capture: true });
            window.removeEventListener('mouseup', handleMouseUp, { capture: true });
            window.removeEventListener('keydown', handleKeyDown, { capture: true });
        };
    }, [handleMouseDown, handleMouseMove, handleMouseUp, handleKeyDown]);

    /**
     * スナップ点の設定（外部から呼び出し可能）
     */
    const setSnapPoint = useCallback((point: Point | null) => {
        snapPointRef.current = point;
    }, []);

    return {
        mouseState,
        keyboardState,
        isLeftClick: mouseState.leftDown && !mouseState.rightDown && !mouseState.isChord,
        isRightClick: mouseState.rightDown && !mouseState.leftDown && !mouseState.isChord,
        isChord: mouseState.isChord,
        currentPosition: mouseState.currentPos,
        snapPoint: snapPointRef.current,
        setSnapPoint,
    };
}
