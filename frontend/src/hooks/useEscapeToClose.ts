/**
 * Esc でモーダル・パネルを閉じる共通フック（2026-08-11 UX検査）
 *
 * なぜ要るか:
 *   実測で、開けるモーダル11個のうち Esc で閉じられるのは1つだけだった。
 *   「開いたが閉じ方が分からない」は初心者がその場で詰まる典型で、
 *   この製品の利用者（60代・PC操作は初心者寄り）には特に効く。
 *   閉じるボタンは各モーダルにあるが、位置も形も揃っておらず探させている。
 *
 * 設計上の判断:
 * - **日本語入力の変換中（IME）は閉じない**。変換確定のつもりで押した Esc で
 *   モーダルごと消えると、入力中の値が失われる（現場名・符号・寸法は手入力が多い）
 * - 背景クリックでは閉じない。入力途中に画面外を押して消える事故の方が高くつく
 * - 実行中の処理は止めない（積算・取込はサーバ側で走り続け、進捗カードで追える）
 */
import { useEffect } from 'react';

export function useEscapeToClose(onClose: () => void, enabled: boolean = true): void {
    useEffect(() => {
        if (!enabled) return;
        const onKey = (e: KeyboardEvent) => {
            if (e.key !== 'Escape') return;
            // IME 変換中（日本語入力の確定前）は閉じない
            if (e.isComposing || (e as unknown as { keyCode?: number }).keyCode === 229) return;
            onClose();
        };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [onClose, enabled]);
}
