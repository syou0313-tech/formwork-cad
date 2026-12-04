/**
 * 案内のチャット（2026-12-04）: 製品の使い方を答える、右下の吹き出し型の窓。
 *
 * - 全画面に 1 つ（app/layout.tsx）。出す・出さないはここで決める:
 *   ログインせずに開ける画面・未ログイン・サーバーが 404 を返す環境（機能が切ってある）では何も出さない
 * - 答えは届いた順に 1 つの吹き出しへ足す。送信中は入力を止め「止める」を出す
 * - 会話はタブの中だけで保つ（sessionStorage）。データは変えない
 * - 重なりは後ろの窓（z-50）より下。取込の進み具合（作業画面の右下）が出ている間は、その左へ寄る
 */
'use client';

import React, { useEffect, useRef, useState } from 'react';
import { usePathname } from 'next/navigation';
import { useAuthStore } from '@/store/useAuthStore';
import { useProjectStore } from '@/store/useProjectStore';
import { checkSupportChatAvailable, streamSupportChat, type SupportChatAvailability } from './supportChatApi';
import {
    EXAMPLE_QUESTIONS, GREETING, MAX_MESSAGE_LENGTH, appendToLast, buildContext, isPublicPath, isWorkScreen,
    loadMessages, saveMessages, settle, toRequestMessages, type SupportChatMessage,
} from './supportChatModel';

export function SupportChat() {
    const pathname = usePathname() ?? '/';
    const user = useAuthStore(s => s.user);
    const checkAuth = useAuthStore(s => s.checkAuth);
    const importing = useProjectStore(s => !!s.activeImportTask);
    const isPublic = isPublicPath(pathname);
    const [availability, setAvailability] = useState<SupportChatAvailability>('unknown');

    // ログインの状態は既存のストアで見る。作業画面を直接開いた時は誰もストアを埋めないので、1 回だけ確かめる。
    // 一度でも利用者が見えた後は確かめ直さない（ログアウトの途中で「セッションが切れました」を出さない）
    const authAsked = useRef(false);
    useEffect(() => {
        if (user) authAsked.current = true;
        if (isPublic || authAsked.current) return;
        authAsked.current = true;
        void checkAuth();
    }, [user, isPublic, checkAuth]);

    // 使える環境かを確かめる。答え（使える・切ってある）が出たら、読み込み直すまで聞き直さない。
    // 通信の失敗などで分からなかった時だけ、画面を移った時に確かめ直す
    const userId = user?.id;
    useEffect(() => {
        if (isPublic || !userId || availability !== 'unknown') return;
        let cancelled = false;
        void checkSupportChatAvailable(buildContext(pathname)).then(result => {
            if (!cancelled) setAvailability(result);
        });
        return () => { cancelled = true; };
    }, [isPublic, userId, availability, pathname]);

    if (isPublic || !user || availability !== 'on') return null;
    return (
        <SupportChatPanel key={user.id} userId={user.id} pathname={pathname}
            besideImportCard={importing && isWorkScreen(pathname)} />
    );
}

function SupportChatPanel({ userId, pathname, besideImportCard }: {
    userId: string; pathname: string; besideImportCard: boolean;
}) {
    const [open, setOpen] = useState(false);
    const [messages, setMessages] = useState<SupportChatMessage[]>(() => loadMessages(userId));
    const [input, setInput] = useState('');
    const [sending, setSending] = useState(false);
    // 送った時に 404 が返った（開いた後で機能が切られた）。知らせを出し、閉じた後はボタンを出さない
    const [unavailable, setUnavailable] = useState(false);
    const abortRef = useRef<AbortController | null>(null);
    const launcherRef = useRef<HTMLButtonElement | null>(null);
    const inputRef = useRef<HTMLTextAreaElement | null>(null);
    const listRef = useRef<HTMLDivElement | null>(null);
    const wasOpen = useRef(false);

    useEffect(() => { saveMessages(userId, messages); }, [userId, messages]);
    useEffect(() => () => abortRef.current?.abort(), []);

    // 開いたら入力欄へ、閉じたらボタンへフォーカスを戻す
    useEffect(() => {
        if (open) inputRef.current?.focus();
        else if (wasOpen.current) launcherRef.current?.focus();
        wasOpen.current = open;
    }, [open]);

    // 新しい吹き出し・届いた文字が見えるよう、いちばん下まで送る
    useEffect(() => {
        const list = listRef.current;
        if (list) list.scrollTop = list.scrollHeight;
    }, [messages, open]);

    // 入力欄の高さは中身に合わせる（5 行ほどまで）。+2 は上下の枠線の分
    useEffect(() => {
        const field = inputRef.current;
        if (!field) return;
        field.style.height = 'auto';
        field.style.height = `${Math.min(field.scrollHeight + 2, 128)}px`;
    }, [input, open]);

    const send = async (text: string) => {
        const content = text.trim();
        if (!content || sending || unavailable) return;
        const history: SupportChatMessage[] = [...messages, { role: 'user', content }];
        // 答えを足していく空の吹き出しを先に置く
        setMessages([...history, { role: 'assistant', content: '' }]);
        setInput('');
        setSending(true);
        const controller = new AbortController();
        abortRef.current = controller;
        const end = await streamSupportChat(
            { messages: toRequestMessages(history), context: buildContext(pathname) },
            delta => setMessages(current => appendToLast(current, delta)),
            controller.signal,
        );
        abortRef.current = null;
        if (end.type === 'unavailable') setUnavailable(true);
        setMessages(current => settle(current, end));
        setSending(false);
    };

    // 取込の進み具合（幅 520px・右下）が出ている間は、その左へ寄る。狭い画面でも窓の左端が画面の外へ出ない所まで
    const position = besideImportCard ? 'right-[min(548px,calc(100vw-416px))]' : 'right-4';

    if (!open) {
        if (unavailable) return null;
        return (
            <button ref={launcherRef} type="button" onClick={() => setOpen(true)}
                aria-label="使い方を聞く" aria-haspopup="dialog" title="製品の使い方を、案内のチャットで聞く"
                className={`fixed bottom-4 ${position} z-40 flex h-12 items-center gap-2 rounded-full bg-blue-600 pl-3.5 pr-4
                           text-[13px] font-medium text-white shadow-lg shadow-black/50 transition-colors
                           hover:bg-blue-500 active:scale-95`}>
                <Icon path={ICON_CHAT} className="h-5 w-5" />
                使い方を聞く
            </button>
        );
    }

    return (
        <div role="dialog" aria-label="使い方の案内"
            onKeyDown={event => {
                // 日本語の変換中の Esc では閉じない。ほかの Esc の受け手（後ろの窓）までは届かせない
                if (event.key !== 'Escape' || event.nativeEvent.isComposing || event.keyCode === 229) return;
                event.stopPropagation();
                setOpen(false);
            }}
            className={`fixed bottom-4 ${position} z-40 flex h-[600px] max-h-[calc(100vh-5rem)] w-[400px] max-w-[calc(100vw-2rem)]
                       animate-fade-in flex-col overflow-hidden rounded-xl border border-gray-700 bg-gray-900
                       text-gray-100 shadow-2xl`}>
            <header className="flex items-center gap-2.5 border-b border-gray-700 bg-gray-800/60 px-4 py-2.5">
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-blue-600 text-white">
                    <Icon path={ICON_CHAT} className="h-4 w-4" />
                </span>
                <div className="min-w-0 flex-1">
                    <h2 className="text-sm font-semibold leading-tight">使い方の案内</h2>
                    <p className="mt-0.5 text-[11px] leading-tight text-gray-400">操作のしかたにお答えします</p>
                </div>
                <button type="button" onClick={() => setMessages([])} disabled={sending || messages.length === 0}
                    aria-label="会話を消す" title="ここまでの会話を消して、最初からにする"
                    className="rounded border border-gray-600 px-2 py-1 text-[12px] text-gray-300 hover:bg-gray-800
                               disabled:opacity-40 disabled:hover:bg-transparent">
                    会話を消す
                </button>
                <button type="button" onClick={() => setOpen(false)}
                    aria-label="案内を閉じる" title="閉じる（会話は残ります）"
                    className="flex h-8 w-8 shrink-0 items-center justify-center rounded text-gray-400
                               hover:bg-gray-800 hover:text-gray-100">
                    <Icon path={ICON_CLOSE} className="h-4 w-4" />
                </button>
            </header>

            <div ref={listRef} role="log" aria-label="会話" aria-busy={sending}
                className="flex-1 space-y-3 overflow-y-auto px-4 py-4">
                {messages.length === 0 && (
                    <>
                        <Bubble message={{ role: 'assistant', content: GREETING }} />
                        <div className="pt-1">
                            <p className="mb-1.5 text-[12px] text-gray-400">よくある質問</p>
                            <div className="flex flex-col items-start gap-1.5">
                                {EXAMPLE_QUESTIONS.map(question => (
                                    <button key={question} type="button" onClick={() => void send(question)}
                                        className="rounded-full border border-gray-600 px-3.5 py-1.5 text-left text-[13px]
                                                   text-gray-100 transition-colors hover:border-blue-500 hover:bg-gray-800">
                                        {question}
                                    </button>
                                ))}
                            </div>
                        </div>
                    </>
                )}
                {messages.map((message, index) => (
                    <Bubble key={index} message={message}
                        waiting={sending && index === messages.length - 1 && message.content === ''} />
                ))}
            </div>

            <form className="border-t border-gray-700 p-3"
                onSubmit={event => { event.preventDefault(); void send(input); }}>
                <div className="flex items-end gap-2">
                    {/* 送信中は書けなくする。disabled にするとフォーカスが外れ、Esc や Tab が効かなくなるので readOnly */}
                    <textarea ref={inputRef} value={input} rows={1} maxLength={MAX_MESSAGE_LENGTH}
                        readOnly={sending || unavailable} aria-label="質問を書く" placeholder="知りたい事を書いてください"
                        onChange={event => setInput(event.target.value)}
                        onKeyDown={event => {
                            if (event.key !== 'Enter' || event.shiftKey) return;
                            // 日本語の変換を確定する Enter では送らない（229 は変換の確定を先に知らせるブラウザ向け）
                            if (event.nativeEvent.isComposing || event.keyCode === 229) return;
                            event.preventDefault();
                            void send(input);
                        }}
                        className="min-h-[40px] flex-1 resize-none rounded-lg border border-gray-600 bg-gray-800 px-3 py-2
                                   text-[14px] leading-relaxed text-gray-100 placeholder:text-gray-400
                                   read-only:opacity-60 focus:border-blue-500 focus:outline-none" />
                    {sending ? (
                        <button type="button" onClick={() => abortRef.current?.abort()} aria-label="止める"
                            title="答えを途中で止める"
                            className="flex h-10 shrink-0 items-center gap-1.5 rounded-lg border border-gray-600 px-3
                                       text-[13px] text-gray-200 hover:bg-gray-800">
                            <span aria-hidden="true" className="h-2.5 w-2.5 rounded-[2px] bg-gray-200" />
                            止める
                        </button>
                    ) : (
                        <button type="submit" disabled={!input.trim() || unavailable} aria-label="送信" title="送信（Enter）"
                            className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-blue-600 text-white
                                       transition-colors hover:bg-blue-500 active:scale-95
                                       disabled:bg-gray-700 disabled:text-gray-500 disabled:active:scale-100">
                            <Icon path={ICON_SEND} className="h-4 w-4" />
                        </button>
                    )}
                </div>
                <p className="mt-1.5 text-[11px] text-gray-400">Enter で送信・Shift+Enter で改行</p>
            </form>
        </div>
    );
}

/** 吹き出し: 利用者は右（青）・案内役は左（灰）。誤りの知らせは既存の注意の色（琥珀） */
function Bubble({ message, waiting = false }: { message: SupportChatMessage; waiting?: boolean }) {
    const mine = message.role === 'user';
    return (
        <div className={`flex ${mine ? 'justify-end' : 'justify-start'}`}>
            <div data-testid={`support-chat-${message.role}`}
                className={`max-w-[85%] whitespace-pre-wrap break-words rounded-2xl px-3.5 py-2.5 text-[14px] leading-relaxed ${
                    mine ? 'rounded-br-md bg-blue-600 text-white'
                    : message.error ? 'rounded-bl-md border border-amber-600/60 bg-amber-900/20 text-amber-200'
                    : 'rounded-bl-md border border-gray-700 bg-gray-800 text-gray-100'}`}>
                <span className="sr-only">{mine ? 'あなた: ' : '案内役: '}</span>
                {waiting ? (
                    <span role="status" aria-label="答えを作っています" className="flex h-[22px] items-center gap-1">
                        {[0, 1, 2].map(dot => (
                            <span key={dot} style={{ animationDelay: `${dot * 160}ms` }}
                                className="support-chat-dot h-1.5 w-1.5 rounded-full bg-gray-300" />
                        ))}
                    </span>
                ) : message.content}
            </div>
        </div>
    );
}

const ICON_CHAT = 'M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z';
const ICON_CLOSE = 'M18 6 6 18M6 6l12 12';
const ICON_SEND = 'M12 19V5M5 12l7-7 7 7';

function Icon({ path, className }: { path: string; className: string }) {
    return (
        <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2}
            strokeLinecap="round" strokeLinejoin="round" className={className}>
            <path d={path} />
        </svg>
    );
}
