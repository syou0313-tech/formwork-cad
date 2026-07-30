/**
 * エラーコード→日本語の安全網（WS-F・2026-07-31）
 *
 * SSoT はバックエンド（src/core/error_codes.py）が返す message。
 * ここはバックエンドが message を返せなかった場合（通信断・想定外の応答形）の
 * 最後の砦。生の英語スタックを顧客の第一表示に出さない。
 */
const CODE_MESSAGES: Record<string, string> = {
    E_PAGE_NOT_PLAN: 'このページは伏図ではないようです。伏図のページを選び直してください。',
    E_NO_MEMBERS: '部材を1件も読み取れませんでした。ページや画質を確認してください。',
    E_DIM_ZERO: '建物寸法を読み取れませんでした。',
    E_GRID_NONE: '通り芯を読み取れませんでした。',
    E_GRID_RANGE: '部材が参照する通り芯が通り芯表に見つかりません。',
    E_AI_TRUNCATED: 'AIの応答が長すぎて途中で切れました。もう一度実行してください。',
    E_AI_BLOCKED: 'AIが応答を返しませんでした。時間をおいて再実行してください。',
    E_AI_RATE_LIMIT: 'AIの利用上限に達しました。1〜2分待ってから再実行してください。',
    E_AI_PARSE: 'AIの応答を解釈できませんでした。再実行してください。',
    E_PREPROCESS: '図面ファイルを処理できませんでした。',
    E_INTERNAL: '処理中に予期しないエラーが発生しました。時間をおいて再実行してください。',
};

/** API エラー → ユーザー向け日本語文言（詳細は console にのみ残す） */
export function formatApiError(e: any): string {
    const data = e?.response?.data;
    // 統一エラーフォーマット {error: {code, message}}（backend error_handlers）
    const message: string | undefined =
        data?.error?.message ?? (typeof data?.detail === 'string' ? data.detail : undefined);
    const code: string | undefined = data?.error?.code ?? data?.error_code;

    if (message && hasJapanese(message)) return message;
    if (code && CODE_MESSAGES[code]) return CODE_MESSAGES[code];
    if (message) return `${CODE_MESSAGES.E_INTERNAL}（詳細: ${message.slice(0, 120)}）`;
    if (e?.message === 'Network Error') return 'サーバーに接続できません。回線を確認してください。';
    return CODE_MESSAGES.E_INTERNAL;
}

function hasJapanese(s: string): boolean {
    return /[぀-ヿ一-鿿]/.test(s);
}

export function messageForCode(code: string): string {
    return CODE_MESSAGES[code] ?? CODE_MESSAGES.E_INTERNAL;
}
