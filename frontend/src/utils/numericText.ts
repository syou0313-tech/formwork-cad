/**
 * 数値の入力の読み方（表のセルとプロパティ欄で同じにする）
 *
 * 日本語入力のままでも一意に読める全角の数字・小数点・符号だけ半角へそろえる。
 * 「。」は日本語入力のまま小数点を打つと出る。「，」は桁区切りか小数点か読めないので受けない。
 */
export function normalizeNumericText(raw: unknown): string {
    return String(raw ?? '')
        .normalize('NFKC')
        .replace(/[−‐–—ー]/g, '-')
        .replace(/。/g, '.')
        .trim();
}

// 10 進の普通の数だけ。Number() は 1e3・0x10・Infinity も数にするので先に形を見る
export const PLAIN_NUMBER = /^[+-]?(?:\d+\.?\d*|\.\d+)$/;
