import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ error: vi.fn(), dismiss: vi.fn() }));
vi.mock('sonner', () => ({ toast: { error: mocks.error, dismiss: mocks.dismiss } }));

import { formatApiError, messageFromErrorBody, notifyApiError, taskFailureMessage } from './errorMessages';

const withResponse = (status: number, data: unknown) => ({ response: { status, data }, message: `Request failed with status code ${status}` });

describe('messageFromErrorBody', () => {
    it.each([
        ['統一形式', 409, { error: { code: 'CONFLICT', message: '承認済みのため編集できません', details: {} } }, '承認済みのため編集できません'],
        ['detail 文字列', 400, { detail: '階名が重複しています' }, '階名が重複しています'],
        ['detail 配列・日本語', 422, { detail: [{ msg: '幅は正の数です' }, { msg: 'x' }] }, '幅は正の数です（ほか 1 件）'],
        ['detail 配列・英語のみ', 422, { detail: [{ msg: 'Field required' }, { msg: 'Input should be' }] }, '入力内容を確認してください（2 件）。'],
        ['error 文字列（旧 429）', 429, { error: 'Rate limit exceeded: 10 per 1 minute' }, '操作の回数が上限に達しました。1 分ほど待ってからもう一度お試しください。'],
        ['英語のみ 422', 422, { error: { code: 'VALIDATION_ERROR', message: 'bad' } }, '入力内容を確認してください。'],
        ['code のみ', 500, { error: { code: 'E_AI_PARSE' } }, 'AIの応答を解釈できませんでした。再実行してください。'],
        ['error_code', 500, { error_code: 'E_NO_MEMBERS' }, '部材を1件も読み取れませんでした。ページや画質を確認してください。'],
    ])('%s', (_name, status, data, expected) => {
        expect(messageFromErrorBody(status, data)).toBe(expected);
    });

    it.each([
        [500, { detail: 'Internal Server Error' }],
        [502, '<html>Bad Gateway</html>'],
        [503, null],
    ])('%s の英語や読めない本文は既定文言へ', (status, data) => {
        expect(messageFromErrorBody(status, data, '保存に失敗しました')).toBe('保存に失敗しました');
    });

    it.each([
        [403, { detail: 'Not enough permissions' }, 'この操作を行う権限がありません。'],
        [404, { detail: 'Member not found' }, '対象が見つかりません。他の操作で削除された可能性があります。画面を更新して確認してください。'],
    ])('英語の %s は再実行を勧めない固定文へ', (status, data, expected) => {
        expect(messageFromErrorBody(status, data, '保存に失敗しました')).toBe(expected);
    });

    it('日本語の 403・404 はサーバーの理由のまま', () => {
        expect(messageFromErrorBody(404, { error: { message: '図面が見つかりません' } })).toBe('図面が見つかりません');
    });

    it('既定文言が無ければ予期しないエラーの案内', () => {
        expect(messageFromErrorBody(500, {})).toContain('予期しないエラー');
    });
});

describe('formatApiError', () => {
    it.each([
        ['応答あり', withResponse(409, { error: { message: '別の操作と重なりました' } }), '別の操作と重なりました'],
        ['Network Error', { message: 'Network Error' }, 'サーバーに接続できません。回線を確認してください。'],
        ['時間切れ', { code: 'ECONNABORTED', message: 'timeout of 15000ms exceeded' }, 'サーバーの応答がありません。時間をおいて確認してください。'],
        ['日本語の Error', new Error('積算がタイムアウトしました'), '積算がタイムアウトしました'],
    ])('%s', (_name, error, expected) => {
        expect(formatApiError(error, '既定')).toBe(expected);
    });

    it('英語の Error は既定文言へ', () => {
        expect(formatApiError(new Error('Calculation failed'), '既定')).toBe('既定');
        expect(formatApiError(undefined, '既定')).toBe('既定');
    });

    it('どの形でも [object Object] と System Error と英語を出さない', () => {
        const samples = [
            withResponse(422, { detail: [{ loc: ['body', 'width'], msg: 'Input should be a valid number' }] }),
            withResponse(500, { detail: { nested: 'object' } }),
            withResponse(500, { error: { message: { nested: 'object' } } }),
            withResponse(500, 'System Error'),
            new Error('Request failed with status code 500'),
        ];
        for (const sample of samples) {
            const text = formatApiError(sample);
            expect(text).not.toContain('[object Object]');
            expect(text).not.toContain('System Error');
            expect(text).not.toMatch(/Request failed|Input should/);
        }
    });
});

describe('notifyApiError', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        vi.spyOn(console, 'error').mockImplementation(() => {});
    });

    it('同じ文言は同じ id になり、画面上は 1 件にまとまる', () => {
        const error = withResponse(409, { error: { message: '重なりました' } });
        notifyApiError(error);
        notifyApiError(error);
        notifyApiError(error);
        const ids = mocks.error.mock.calls.map(call => call[1].id);
        expect(new Set(ids)).toEqual(new Set(['重なりました']));
    });

    it('id を渡すと進行中の通知を置き換える', () => {
        notifyApiError(new Error('x'), { fallback: '保管に失敗しました', id: 'toast-1' });
        expect(mocks.error).toHaveBeenCalledWith('保管に失敗しました', { id: 'toast-1' });
    });

    it('固定文と接頭辞を指定できる', () => {
        notifyApiError(withResponse(500, { detail: '理由' }), { message: '一部を取得できませんでした', id: 'a' });
        expect(mocks.error).toHaveBeenLastCalledWith('一部を取得できませんでした', { id: 'a' });
        notifyApiError(withResponse(500, { detail: '理由' }), { prefix: 'インポート失敗: ' });
        expect(mocks.error).toHaveBeenLastCalledWith('インポート失敗: 理由', { id: 'インポート失敗: 理由' });
    });

    it('401 は共通処理が案内するので重ねず、進行中の通知だけ消す', () => {
        notifyApiError(withResponse(401, { error: { message: '認証が必要です' } }), { id: 'toast-1' });
        expect(mocks.error).not.toHaveBeenCalled();
        expect(mocks.dismiss).toHaveBeenCalledWith('toast-1');
    });
});

describe('taskFailureMessage', () => {
    it('表示用の result.message を使い、生の error は見ない', () => {
        expect(taskFailureMessage(
            { result: { message: 'エラー: 図面ファイルを処理できませんでした' }, error: 'psycopg secret host=10.0.0.1' },
            '失敗しました',
        )).toBe('図面ファイルを処理できませんでした');
    });

    it.each([
        ['英語の error', { error: 'psycopg secret host=10.0.0.1', result: { status: 'failed' } }],
        ['英語の message', { error: 'boom', result: { message: 'Internal error' } }],
        ['result なし', { error: null, result: null }],
        ['何もなし', {}],
    ])('%s は既定文言へ', (_name, task) => {
        expect(taskFailureMessage(task, '失敗しました')).toBe('失敗しました');
    });

    it('日本語の error は残す（result に文が無い失敗）', () => {
        expect(taskFailureMessage({ error: '計算エンジンで失敗しました' }, '失敗しました')).toBe('計算エンジンで失敗しました');
    });
});
