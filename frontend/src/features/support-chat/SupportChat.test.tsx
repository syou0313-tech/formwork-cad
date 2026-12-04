/**
 * 案内のチャットの画面（2026-12-04）
 *
 * 固定する仕様（docs/verification/2026-12-04-support-chat/SPEC.md の「frontend」）:
 *   - ログイン済みで、サーバーが使えると答えた時だけ右下にボタンを出す（404・未ログイン・ログイン画面では出さない）
 *   - 開閉できる。送ると吹き出しが増え、届いた文字は 1 つの吹き出しへ足される
 *   - error の message はそのまま、通信が切れた時は決まった文言を、案内役の吹き出しに出す
 *   - 日本語の変換中の Enter では送らない。送信中は入力を止め「止める」を出す
 *   - 会話はタブの中（sessionStorage）に 20 件まで残る
 * 通信は fetch だけを差し替え、本文の読み取り（supportChatApi）は実物を通す。
 */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const PROJECT_ID = '0f8fad5b-d9cb-469f-a165-70867728950e';

const mocks = vi.hoisted(() => ({
    pathname: '/projects',
    auth: { user: { id: 'user-1' } as { id: string } | null, checkAuth: vi.fn() },
    project: { activeImportTask: null as object | null },
    apiGet: vi.fn(),
}));

vi.mock('next/navigation', () => ({ usePathname: () => mocks.pathname }));
vi.mock('@/store/useAuthStore', () => ({
    useAuthStore: (selector: (state: typeof mocks.auth) => unknown) => selector(mocks.auth),
}));
vi.mock('@/store/useProjectStore', () => ({
    useProjectStore: (selector: (state: typeof mocks.project) => unknown) => selector(mocks.project),
}));
vi.mock('@/services/api', () => ({ API_URL: '', api: { get: mocks.apiGet } }));

import { SupportChat } from './SupportChat';

type Stream = { push: (text: string) => void; close: () => void };

const encoder = new TextEncoder();
const sse = (event: string, data: unknown) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;

/** 差し替えた fetch。会話が空の要求（使えるかの確かめ）には probeStatus を、会話つきの要求には chat の答えを返す */
let probeStatus = 422;
let chat: (init: RequestInit) => Response | Promise<Response>;
let streams: Stream[];
let chatBodies: { messages: { role: string; content: string }[]; context: Record<string, unknown> }[];
const fetchMock = vi.fn(async (_url: string, init: RequestInit) => {
    const body = JSON.parse(init.body as string);
    if (body.messages.length === 0) return new Response('{}', { status: probeStatus });
    chatBodies.push(body);
    return chat(init);
});

/** 試験の側から文字を流せる答え。「止める」（signal）で本文を打ち切る */
function streamResponse(init: RequestInit): Response {
    let controller!: ReadableStreamDefaultController<Uint8Array>;
    const body = new ReadableStream<Uint8Array>({ start(c) { controller = c; } });
    init.signal?.addEventListener('abort', () => controller.error(new DOMException('aborted', 'AbortError')));
    streams.push({ push: text => controller.enqueue(encoder.encode(text)), close: () => controller.close() });
    return new Response(body, { status: 200, headers: { 'Content-Type': 'text/event-stream' } });
}

async function openChat() {
    fireEvent.click(await screen.findByRole('button', { name: '使い方を聞く' }));
    return screen.getByRole('dialog', { name: '使い方の案内' });
}

function ask(text: string) {
    const field = screen.getByRole('textbox', { name: '質問を書く' });
    fireEvent.change(field, { target: { value: text } });
    fireEvent.keyDown(field, { key: 'Enter' });
}

const bubbles = (role: 'user' | 'assistant') => screen.queryAllByTestId(`support-chat-${role}`);
const settled = () => act(async () => { await new Promise(resolve => setTimeout(resolve, 0)); });

beforeEach(() => {
    sessionStorage.clear();
    mocks.pathname = '/projects';
    mocks.auth.user = { id: 'user-1' };
    mocks.auth.checkAuth.mockReset();
    mocks.project.activeImportTask = null;
    mocks.apiGet.mockReset();
    probeStatus = 422;
    chat = streamResponse;
    streams = [];
    chatBodies = [];
    fetchMock.mockClear();
    vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
});

describe('出す・出さない', () => {
    it('使える環境では右下にボタンを出す（確かめは会話が空の要求・cookie つき）', async () => {
        render(<SupportChat />);
        expect(await screen.findByRole('button', { name: '使い方を聞く' })).toBeVisible();
        const [url, init] = fetchMock.mock.calls[0];
        expect(url).toBe('/api/support/chat');
        expect(init).toMatchObject({ method: 'POST', credentials: 'include' });
        expect(JSON.parse(init.body as string)).toEqual({
            messages: [], context: { path: '/projects', project_id: null, screen: '案件の一覧' },
        });
    });

    it('サーバーが 404 を返す環境（機能が切ってある）では、ボタンを出さない', async () => {
        probeStatus = 404;
        render(<SupportChat />);
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
        await settled();
        expect(screen.queryByRole('button', { name: '使い方を聞く' })).not.toBeInTheDocument();
    });

    it('404 の後は、画面を移っても聞き直さない（切ってある環境で、移るたびに 404 を出さない）', async () => {
        probeStatus = 404;
        const { rerender } = render(<SupportChat />);
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
        await settled();
        mocks.pathname = `/projects/${PROJECT_ID}`;
        rerender(<SupportChat />);
        await settled();
        expect(fetchMock).toHaveBeenCalledTimes(1);
        expect(screen.queryByRole('button', { name: '使い方を聞く' })).not.toBeInTheDocument();
    });

    it('サーバーの失敗で分からなかった時は、画面を移った時に確かめ直す', async () => {
        probeStatus = 502;
        const { rerender } = render(<SupportChat />);
        await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
        await settled();
        expect(screen.queryByRole('button', { name: '使い方を聞く' })).not.toBeInTheDocument();
        probeStatus = 422;
        mocks.pathname = `/projects/${PROJECT_ID}`;
        rerender(<SupportChat />);
        expect(await screen.findByRole('button', { name: '使い方を聞く' })).toBeVisible();
    });

    it('ログイン画面などログインせずに開ける画面では、出さず、何も問い合わせない', async () => {
        mocks.auth.user = null;
        for (const pathname of ['/login', '/', '/invite/abc', '/terms', '/privacy']) {
            mocks.pathname = pathname;
            const { unmount } = render(<SupportChat />);
            await settled();
            expect(screen.queryByRole('button')).not.toBeInTheDocument();
            unmount();
        }
        expect(fetchMock).not.toHaveBeenCalled();
        expect(mocks.auth.checkAuth).not.toHaveBeenCalled();
    });

    it('ログインの状態がまだ分からない時は、既存の確かめを 1 回だけ呼び、分かってから出す', async () => {
        mocks.auth.user = null;
        mocks.pathname = `/projects/${PROJECT_ID}`;
        const { rerender } = render(<SupportChat />);
        await settled();
        expect(mocks.auth.checkAuth).toHaveBeenCalledTimes(1);
        expect(fetchMock).not.toHaveBeenCalled();
        expect(screen.queryByRole('button')).not.toBeInTheDocument();

        mocks.auth.user = { id: 'user-1' };
        rerender(<SupportChat />);
        expect(await screen.findByRole('button', { name: '使い方を聞く' })).toBeVisible();

        // ログアウトで利用者が消えた後は、消すだけで確かめ直さない
        mocks.auth.user = null;
        rerender(<SupportChat />);
        expect(screen.queryByRole('button')).not.toBeInTheDocument();
        expect(mocks.auth.checkAuth).toHaveBeenCalledTimes(1);
    });

    it('取込の進み具合が右下に出ている作業画面では、その左へ寄る', async () => {
        mocks.pathname = `/projects/${PROJECT_ID}`;
        const { rerender } = render(<SupportChat />);
        const launcher = await screen.findByRole('button', { name: '使い方を聞く' });
        expect(launcher).toHaveClass('right-4');

        mocks.project.activeImportTask = { taskId: 'task-1' };
        rerender(<SupportChat />);
        const beside = 'right-[min(548px,calc(100vw-416px))]';
        expect(screen.getByRole('button', { name: '使い方を聞く' })).toHaveClass(beside);
        expect(screen.getByRole('button', { name: '使い方を聞く' })).not.toHaveClass('right-4');
        fireEvent.click(screen.getByRole('button', { name: '使い方を聞く' }));
        expect(screen.getByRole('dialog', { name: '使い方の案内' })).toHaveClass(beside);

        // 案件の一覧などほかの画面では、取込が続いていても寄らない（進み具合を出すのは作業画面だけ）
        mocks.pathname = '/projects';
        rerender(<SupportChat />);
        expect(screen.getByRole('dialog', { name: '使い方の案内' })).toHaveClass('right-4');
    });
});

describe('開閉', () => {
    it('ボタンで開き、入力欄にフォーカスが入る。最初は例の質問を 3 つ出す', async () => {
        render(<SupportChat />);
        const dialog = await openChat();
        expect(screen.queryByRole('button', { name: '使い方を聞く' })).not.toBeInTheDocument();
        expect(screen.getByRole('textbox', { name: '質問を書く' })).toHaveFocus();
        for (const question of ['図面はどこから取り込みますか', '質問の一覧はどこで答えますか', '帳票はどう出しますか']) {
            expect(within(dialog).getByRole('button', { name: question })).toBeVisible();
        }
    });

    it('閉じるボタンと Esc で閉じ、フォーカスがボタンへ戻る（変換中の Esc では閉じない）', async () => {
        render(<SupportChat />);
        await openChat();
        fireEvent.click(screen.getByRole('button', { name: '案内を閉じる' }));
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        expect(screen.getByRole('button', { name: '使い方を聞く' })).toHaveFocus();

        await openChat();
        const field = screen.getByRole('textbox', { name: '質問を書く' });
        fireEvent.keyDown(field, { key: 'Escape', isComposing: true });
        expect(screen.getByRole('dialog')).toBeInTheDocument();
        fireEvent.keyDown(field, { key: 'Escape' });
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });

    it('例の質問を押すと、そのまま送る', async () => {
        render(<SupportChat />);
        await openChat();
        fireEvent.click(screen.getByRole('button', { name: '帳票はどう出しますか' }));
        await waitFor(() => expect(chatBodies).toHaveLength(1));
        expect(chatBodies[0].messages).toEqual([{ role: 'user', content: '帳票はどう出しますか' }]);
        expect(screen.queryByText('よくある質問')).not.toBeInTheDocument();
    });
});

describe('送信と答え', () => {
    it('送ると利用者の吹き出しが増え、送信中は入力を止めて「止める」を出す', async () => {
        mocks.pathname = `/projects/${PROJECT_ID}`;
        render(<SupportChat />);
        await openChat();
        ask('図面はどこから取り込みますか');

        expect(bubbles('user')).toHaveLength(1);
        expect(bubbles('user')[0]).toHaveTextContent('図面はどこから取り込みますか');
        expect(screen.getByRole('status', { name: '答えを作っています' })).toBeInTheDocument();
        const field = screen.getByRole('textbox', { name: '質問を書く' });
        expect(field).toHaveValue('');
        expect(field).toHaveAttribute('readonly');
        expect(screen.getByRole('button', { name: '止める' })).toBeVisible();
        expect(screen.queryByRole('button', { name: '送信' })).not.toBeInTheDocument();

        await waitFor(() => expect(chatBodies).toHaveLength(1));
        expect(chatBodies[0]).toEqual({
            messages: [{ role: 'user', content: '図面はどこから取り込みますか' }],
            context: { path: `/projects/${PROJECT_ID}`, project_id: PROJECT_ID, screen: '案件の作業画面' },
        });
    });

    it('delta は届いた順に 1 つの吹き出しへ足される（塊が出来事の途中で切れても崩れない）', async () => {
        render(<SupportChat />);
        await openChat();
        ask('図面はどこから取り込みますか');
        await waitFor(() => expect(streams).toHaveLength(1));

        const second = sse('delta', { text: '「図面を取り込む」を押します。' });
        await act(async () => {
            streams[0].push(sse('delta', { text: '左の欄の' }) + second.slice(0, 20));
        });
        await waitFor(() => expect(bubbles('assistant')[0]).toHaveTextContent('左の欄の'));
        expect(screen.queryByRole('status', { name: '答えを作っています' })).not.toBeInTheDocument();
        await act(async () => {
            streams[0].push(second.slice(20) + sse('done', { usage: { input_tokens: 10, output_tokens: 5 } }));
        });

        await waitFor(() => expect(screen.getByRole('button', { name: '送信' })).toBeInTheDocument());
        expect(bubbles('assistant')).toHaveLength(1);
        expect(bubbles('assistant')[0]).toHaveTextContent('左の欄の「図面を取り込む」を押します。');
        expect(screen.getByRole('textbox', { name: '質問を書く' })).not.toHaveAttribute('readonly');

        // 次の質問には、ここまでの会話を古い順に付ける
        ask('その後は');
        await waitFor(() => expect(chatBodies).toHaveLength(2));
        expect(chatBodies[1].messages).toEqual([
            { role: 'user', content: '図面はどこから取り込みますか' },
            { role: 'assistant', content: '左の欄の「図面を取り込む」を押します。' },
            { role: 'user', content: 'その後は' },
        ]);
    });

    it('error の message を、そのまま案内役の吹き出しに出す（次の質問の会話には入れない）', async () => {
        render(<SupportChat />);
        await openChat();
        ask('帳票はどう出しますか');
        await waitFor(() => expect(streams).toHaveLength(1));
        await act(async () => {
            streams[0].push(sse('error', { code: 'limit', message: '今日の質問の回数が上限（200 回）に達しました。明日また使えます。' }));
        });

        await waitFor(() => expect(bubbles('assistant')).toHaveLength(1));
        expect(bubbles('assistant')[0]).toHaveTextContent('今日の質問の回数が上限（200 回）に達しました。明日また使えます。');
        expect(screen.queryByRole('button', { name: '止める' })).not.toBeInTheDocument();

        ask('もう一度');
        await waitFor(() => expect(chatBodies).toHaveLength(2));
        expect(chatBodies[1].messages).toEqual([
            { role: 'user', content: '帳票はどう出しますか' },
            { role: 'user', content: 'もう一度' },
        ]);
    });

    it('通信が切れた時（つながらない・途中で終わる）は、決まった文言を出す。途中まで届いた答えは残す', async () => {
        chat = () => { throw new TypeError('Failed to fetch'); };
        render(<SupportChat />);
        await openChat();
        ask('図面はどこから取り込みますか');
        await waitFor(() => expect(bubbles('assistant')).toHaveLength(1));
        expect(bubbles('assistant')[0]).toHaveTextContent('通信が切れました。もう一度送ってください');

        chat = streamResponse;
        ask('図面はどこから取り込みますか');
        await waitFor(() => expect(streams).toHaveLength(1));
        await act(async () => {
            streams[0].push(sse('delta', { text: '左の欄の' }));
            streams[0].close();
        });
        await waitFor(() => expect(bubbles('assistant')).toHaveLength(3));
        expect(bubbles('assistant')[1]).toHaveTextContent('左の欄の');
        expect(bubbles('assistant')[2]).toHaveTextContent('通信が切れました。もう一度送ってください');
    });

    it('「止める」で打ち切ると、届いた分だけを残し、誤りは出さない', async () => {
        render(<SupportChat />);
        await openChat();
        ask('図面はどこから取り込みますか');
        await waitFor(() => expect(streams).toHaveLength(1));
        await act(async () => { streams[0].push(sse('delta', { text: '左の欄の' })); });
        await waitFor(() => expect(bubbles('assistant')[0]).toHaveTextContent('左の欄の'));

        fireEvent.click(screen.getByRole('button', { name: '止める' }));
        await waitFor(() => expect(screen.getByRole('button', { name: '送信' })).toBeInTheDocument());
        expect(bubbles('assistant')).toHaveLength(1);
        expect(bubbles('assistant')[0]).toHaveTextContent('左の欄の');

        // 何も届く前に止めた時は、空の吹き出しを残さない
        ask('帳票はどう出しますか');
        await waitFor(() => expect(streams).toHaveLength(2));
        fireEvent.click(screen.getByRole('button', { name: '止める' }));
        await waitFor(() => expect(screen.getByRole('button', { name: '送信' })).toBeInTheDocument());
        expect(bubbles('assistant')).toHaveLength(1);
        expect(bubbles('user')).toHaveLength(2);
    });

    it('送った時に 404 が返ったら知らせを出し、閉じた後はボタンを出さない', async () => {
        chat = () => new Response('{"detail":"案内のチャットは使えません"}', { status: 404 });
        render(<SupportChat />);
        await openChat();
        ask('図面はどこから取り込みますか');
        await waitFor(() => expect(bubbles('assistant')).toHaveLength(1));
        expect(bubbles('assistant')[0]).toHaveTextContent('案内のチャットは、いまは使えません。');

        fireEvent.click(screen.getByRole('button', { name: '案内を閉じる' }));
        expect(screen.queryByRole('button', { name: '使い方を聞く' })).not.toBeInTheDocument();
    });
});

describe('キーボード', () => {
    it('日本語の変換中の Enter では送らない。Shift+Enter でも送らない。変換の外の Enter で送る', async () => {
        render(<SupportChat />);
        await openChat();
        const field = screen.getByRole('textbox', { name: '質問を書く' });
        fireEvent.change(field, { target: { value: 'ちょうひょう' } });

        fireEvent.keyDown(field, { key: 'Enter', isComposing: true });
        fireEvent.keyDown(field, { key: 'Enter', keyCode: 229 });
        fireEvent.keyDown(field, { key: 'Enter', shiftKey: true });
        await settled();
        expect(chatBodies).toHaveLength(0);
        expect(bubbles('user')).toHaveLength(0);
        expect(field).toHaveValue('ちょうひょう');

        fireEvent.change(field, { target: { value: '帳票はどう出しますか' } });
        fireEvent.keyDown(field, { key: 'Enter' });
        await waitFor(() => expect(chatBodies).toHaveLength(1));
        expect(bubbles('user')[0]).toHaveTextContent('帳票はどう出しますか');
    });

    it('空白だけでは送れない', async () => {
        render(<SupportChat />);
        await openChat();
        expect(screen.getByRole('button', { name: '送信' })).toBeDisabled();
        ask('   ');
        await settled();
        expect(chatBodies).toHaveLength(0);
    });
});

describe('会話の保存', () => {
    it('タブの中（sessionStorage）に残り、開き直しても続きから出る。「会話を消す」で最初に戻る', async () => {
        const first = render(<SupportChat />);
        await openChat();
        ask('図面はどこから取り込みますか');
        await waitFor(() => expect(streams).toHaveLength(1));
        await act(async () => { streams[0].push(sse('delta', { text: '左の欄からです。' }) + sse('done', { usage: {} })); });
        await waitFor(() => expect(screen.getByRole('button', { name: '送信' })).toBeInTheDocument());
        first.unmount();

        render(<SupportChat />);
        await openChat();
        expect(bubbles('user')[0]).toHaveTextContent('図面はどこから取り込みますか');
        expect(bubbles('assistant')[0]).toHaveTextContent('左の欄からです。');

        fireEvent.click(screen.getByRole('button', { name: '会話を消す' }));
        expect(bubbles('user')).toHaveLength(0);
        expect(screen.getByText('よくある質問')).toBeInTheDocument();
        expect(JSON.parse(sessionStorage.getItem('support-chat:messages:user-1')!)).toEqual([]);
    });

    it('残すのは新しい 20 件まで。別の利用者の会話は出さない', async () => {
        const saved = Array.from({ length: 24 }, (_, i) => ({ role: i % 2 ? 'assistant' : 'user', content: `発言${i}` }));
        sessionStorage.setItem('support-chat:messages:user-1', JSON.stringify(saved));
        sessionStorage.setItem('support-chat:messages:user-2', JSON.stringify([{ role: 'user', content: '別の人の質問' }]));
        render(<SupportChat />);
        await openChat();
        expect(bubbles('user').length + bubbles('assistant').length).toBe(24);
        expect(screen.queryByText('別の人の質問')).not.toBeInTheDocument();

        ask('次の質問');
        await waitFor(() => expect(streams).toHaveLength(1));
        await act(async () => { streams[0].push(sse('delta', { text: '次の答え' }) + sse('done', { usage: {} })); });
        await waitFor(() => {
            const kept = JSON.parse(sessionStorage.getItem('support-chat:messages:user-1')!);
            expect(kept).toHaveLength(20);
            expect(kept.slice(-2)).toEqual([
                { role: 'user', content: '次の質問' }, { role: 'assistant', content: '次の答え' },
            ]);
            expect(kept[0]).toEqual({ role: 'user', content: '発言6' });
        });
    });
});
