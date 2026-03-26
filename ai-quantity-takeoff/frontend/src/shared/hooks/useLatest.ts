/**
 * 🔄 useLatest Hook
 * 
 * ステールクロージャ問題を解決する「魔法の箱」フック。
 * イベントリスナー内で常に最新の値を参照可能にする。
 * 
 * @module shared/hooks/useLatest
 * @description FSD Layer: Shared (Infrastructure)
 * 
 * ## 問題の背景
 * 
 * Reactのイベントリスナーは、定義時点の変数値を「記憶」してしまう（クロージャ）。
 * これにより、後から変数が更新されても、リスナー内では古い値を参照し続ける。
 * 
 * ```typescript
 * // ❌ ステールクロージャの例
 * useEffect(() => {
 *   canvas.on('mouse:down', () => {
 *     console.log(activeTool); // 初期値のまま！
 *   });
 * }, []); // 依存配列が空だと、activeToolの更新が反映されない
 * ```
 * 
 * ## 解決策
 * 
 * useLatestを使用することで、Refオブジェクト経由で常に最新値を参照できる。
 * 
 * ```typescript
 * // ✅ useLatestで解決
 * const activeToolRef = useLatest(activeTool);
 * 
 * useEffect(() => {
 *   canvas.on('mouse:down', () => {
 *     console.log(activeToolRef.current); // 常に最新値！
 *   });
 * }, []); // 依存配列が空でもOK
 * ```
 */

import { useEffect, useRef, MutableRefObject } from 'react';

/**
 * 常に最新の値を参照できるRefを作成するフック
 * 
 * @param value - 追跡したい値
 * @returns 常に最新の値を持つRefオブジェクト
 * 
 * @example
 * ```typescript
 * const count = useState(0);
 * const countRef = useLatest(count);
 * 
 * useEffect(() => {
 *   const handler = () => {
 *     // countRef.currentは常に最新のcount値
 *     console.log('Current count:', countRef.current);
 *   };
 *   
 *   window.addEventListener('click', handler);
 *   return () => window.removeEventListener('click', handler);
 * }, []); // 空の依存配列でOK！
 * ```
 */
export const useLatest = <T>(value: T): MutableRefObject<T> => {
    const ref = useRef<T>(value);

    // 値が変わるたびに、Ref（ホワイトボード）を書き換える
    // useEffectを使うことで、レンダリング後に同期される
    useEffect(() => {
        ref.current = value;
    }, [value]);

    return ref;
};

/**
 * コールバック関数を最新の状態で保持するフック
 * 
 * @param callback - 追跡したいコールバック関数
 * @returns 常に最新のコールバックを持つRefオブジェクト
 * 
 * @example
 * ```typescript
 * const handleClick = useLatestCallback((e) => {
 *   console.log('Clicked with current state:', state);
 * });
 * 
 * useEffect(() => {
 *   element.addEventListener('click', handleClick.current);
 *   return () => element.removeEventListener('click', handleClick.current);
 * }, []);
 * ```
 */
export const useLatestCallback = <T extends (...args: any[]) => any>(
    callback: T
): MutableRefObject<T> => {
    return useLatest(callback);
};

export default useLatest;
