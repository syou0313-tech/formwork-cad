/**
 * API エラーの文言と通知の唯一の出所
 *
 * 文言の正はバックエンド（core/error_handlers.py）が返す日本語の message。
 * ここはそれを読み出し、返せなかった場合（通信断・想定外の応答形・英語の本文）に
 * 日本語へ置き換える。英語の本文や詳細は console にだけ残す。
 */
import { toast } from 'sonner';

const CODE_MESSAGES: Record<string, string> = {
    E_PAGE_NOT_PLAN: 'このページは伏図ではないようです。伏図のページを選び直してください。',
    E_NO_MEMBERS: '部材を1件も読み取れませんでした。ページや画質を確認してください。',
    E_DIM_ZERO: '建物寸法を読み取れませんでした。',
    E_GRID_NONE: '通り芯を読み取れませんでした。',
    E_GRID_RANGE: '部材が参照する通り芯が通り芯表に見つかりません。',
    E_AI_TRUNCATED: 'AIの応答が長すぎて途中で切れました。もう一度実行してください。',
    E_AI_BLOCKED: 'AIが応答を返しませんでした。時間をおいて再実行してください。',
    E_AI_RATE_LIMIT: 'AIの利用上限に達しました。1〜2分待ってから再実行してください。',
    E_AI_COST_LIMIT: 'AIの費用の上限に達するため、読み取りを止めました。会社の管理者が上限を増やすと続けられます。',
    E_AI_COST_RECORD: 'AIの費用を記録できないため、AIへ送りませんでした。時間をおいて、もう一度読み取ってください。',
    E_AI_PARSE: 'AIの応答を解釈できませんでした。再実行してください。',
    E_PREPROCESS: '図面ファイルを処理できませんでした。',
    E_INTERNAL: '処理中に予期しないエラーが発生しました。時間をおいて再実行してください。',
};

const STATUS_MESSAGES: Record<number, string> = {
    403: 'この操作を行う権限がありません。',
    404: '対象が見つかりません。他の操作で削除された可能性があります。画面を更新して確認してください。',
    422: '入力内容を確認してください。',
    429: '操作の回数が上限に達しました。1 分ほど待ってからもう一度お試しください。',
};

function hasJapanese(s: string): boolean {
    return /[぀-ヿ一-鿿]/.test(s);
}

function messageFromDetailList(detail: unknown[]): string {
    const first = detail
        .map(item => (item as { msg?: unknown } | null)?.msg)
        .find((msg): msg is string => typeof msg === 'string' && hasJapanese(msg));
    if (!first) return `入力内容を確認してください（${detail.length} 件）。`;
    return detail.length > 1 ? `${first}（ほか ${detail.length - 1} 件）` : first;
}

/** 応答本文から利用者に見せる日本語を取り出す。fetch と axios の両方から使う */
export function messageFromErrorBody(status: number | undefined, data: unknown, fallback?: string): string {
    const body = (data && typeof data === 'object' ? data : {}) as {
        error?: unknown; detail?: unknown; message?: unknown; error_code?: unknown;
    };
    const errorObject = body.error && typeof body.error === 'object'
        ? body.error as { message?: unknown; code?: unknown }
        : undefined;

    let message: unknown = errorObject?.message;
    if (typeof message !== 'string' || !message) {
        if (typeof body.detail === 'string' && body.detail) message = body.detail;
        else if (Array.isArray(body.detail) && body.detail.length > 0) message = messageFromDetailList(body.detail);
        else if (typeof body.error === 'string' && body.error) message = body.error;
        else message = body.message;
    }
    if (typeof message === 'string' && hasJapanese(message)) return message;

    const code = errorObject?.code ?? body.error_code;
    if (typeof code === 'string' && CODE_MESSAGES[code]) return CODE_MESSAGES[code];
    if (status !== undefined && STATUS_MESSAGES[status]) return STATUS_MESSAGES[status];
    return fallback ?? CODE_MESSAGES.E_INTERNAL;
}

/** 例外 → 利用者に見せる日本語（詳細は console にのみ残す） */
export function formatApiError(e: unknown, fallback?: string): string {
    const error = e as {
        response?: { status?: number; data?: unknown };
        message?: unknown;
        code?: unknown;
    } | null | undefined;
    if (error?.response) return messageFromErrorBody(error.response.status, error.response.data, fallback);
    const message = error?.message;
    if (typeof message === 'string' && hasJapanese(message)) return message;  // 画面側で投げた Error
    if (message === 'Network Error') return 'サーバーに接続できません。回線を確認してください。';
    if (error?.code === 'ECONNABORTED') return 'サーバーの応答がありません。時間をおいて確認してください。';
    return fallback ?? CODE_MESSAGES.E_INTERNAL;
}

/**
 * API エラーを 1 件だけ通知する。
 * - 同じ文言は同じ id になり 1 件にまとまる。id を渡すと進行中の通知を置き換える
 * - 401 は共通処理（services/api.ts）が案内してログイン画面へ送るので重ねない
 */
export function notifyApiError(
    e: unknown,
    options: { fallback?: string; id?: string | number; prefix?: string; message?: string } = {},
): void {
    console.error(e);
    if ((e as { response?: { status?: number } } | null | undefined)?.response?.status === 401) {
        if (options.id !== undefined) toast.dismiss(options.id);
        return;
    }
    const text = `${options.prefix ?? ''}${options.message ?? formatApiError(e, options.fallback)}`;
    toast.error(text, { id: options.id ?? text });
}

/**
 * 失敗したタスクの表示文。result.message が表示用の文（core/error_codes.py）で、
 * error は開発調査用の生の例外文なので英語は出さない
 */
export function taskFailureMessage(
    task: { result?: Record<string, unknown> | null; error?: unknown },
    fallback: string,
): string {
    const message = task.result?.message;
    if (typeof message === 'string' && hasJapanese(message)) return message.replace(/^エラー: /, '');
    return formatApiError(new Error(typeof task.error === 'string' ? task.error : ''), fallback);
}

export function messageForCode(code: string): string {
    return CODE_MESSAGES[code] ?? CODE_MESSAGES.E_INTERNAL;
}
