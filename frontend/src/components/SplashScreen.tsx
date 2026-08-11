'use client';

import { useEffect, useState } from 'react';

// Typing effect messages
// 起動時の表示（2026-08-11 UX検査で日本語化）。
// 旧: "Initializing core systems..." 等の英語のみ。利用者（型枠工事会社の社長・
// PC操作は初心者寄り）には意味が取れず、待たされている理由も伝わらなかった
const MESSAGES = [
    "準備しています…",
    "画面を用意しています…",
    "準備ができました"
];

const SEEN_KEY = 'formwork.splash.seen';

export function SplashScreen({ minDisplayTime = 1200 }: { minDisplayTime?: number }) {
    // **画面遷移のたびに再生しない**（2026-08-11 UX検査で実測: layout.tsx に
    // 置かれているため一覧→エディタ→管理画面の移動ごとに 3.7 秒ブロックしていた）。
    // 業務中に毎回 3.7 秒待たされるのは、この製品の利用者にとって
    // 「固まった」と同義。同じタブの間は1回だけ出す
    const [isVisible, setIsVisible] = useState(true);
    const [isRemoved, setIsRemoved] = useState(false);
    const [loadingText, setLoadingText] = useState("");

    useEffect(() => {
        try {
            if (sessionStorage.getItem(SEEN_KEY)) {
                setIsVisible(false);
                setIsRemoved(true);
                return;
            }
            sessionStorage.setItem(SEEN_KEY, '1');
        } catch {
            // sessionStorage が使えない環境では従来どおり毎回出す（壊さない）
        }
    }, []);



    useEffect(() => {
        // Typing effect
        let currentMsgIndex = 0;
        let charIndex = 0;
        let timeoutId: NodeJS.Timeout;
        let isTyping = true; // Flag to prevent typing after dismiss

        const typeNext = () => {
            if (!isTyping || currentMsgIndex >= MESSAGES.length) return;

            const currentMsg = MESSAGES[currentMsgIndex];
            setLoadingText(currentMsg.substring(0, charIndex + 1));
            charIndex++;

            if (charIndex < currentMsg.length) {
                timeoutId = setTimeout(typeNext, 30);
            } else {
                // Done with this message
                timeoutId = setTimeout(() => {
                    charIndex = 0;
                    currentMsgIndex++;
                    setLoadingText("");
                    typeNext();
                }, 400);
            }
        };

        typeNext();

        // Dismiss logic
        const fadeTimer = setTimeout(() => {
            setIsVisible(false);
            isTyping = false;
        }, minDisplayTime);

        const removeTimer = setTimeout(() => {
            setIsRemoved(true);
        }, minDisplayTime + 1000); // Wait for fade out

        return () => {
            clearTimeout(timeoutId);
            clearTimeout(fadeTimer);
            clearTimeout(removeTimer);
            isTyping = false;
        };
    }, [minDisplayTime]);

    if (isRemoved) return <div />;

    return (
        <div className={`fixed inset-0 z-[100] bg-[#0a0a0f] text-white flex flex-col items-center justify-center transition-opacity duration-700 ${isVisible ? 'opacity-100' : 'opacity-0 pointer-events-none'}`}>
            {/* Background Grid */}
            <div className="absolute inset-0 bg-grid-pattern opacity-20" />

            {/* Scanline */}
            <div className="animate-scanline" />

            {/* Logo Container */}
            <div className="relative z-10 flex flex-col items-center gap-6">
                <div className="flex flex-col md:flex-row items-center gap-2 md:gap-4 scale-90 md:scale-100">
                    {/* Animate Logo */}
                    <div className="relative">
                        <div className="absolute inset-0 bg-blue-500 blur-3xl opacity-20 animate-pulse" />
                        <h1 className="text-5xl md:text-7xl font-bold tracking-tighter bg-clip-text text-transparent bg-gradient-to-r from-blue-400 via-indigo-400 to-purple-400 select-none">
                            型枠積算CAD
                        </h1>
                    </div>
                </div>

                {/* Subtitle / Version */}
                {/* 旧実装は "v2.0.0 • SPATIAL INTELLIGENCE" と英語だけを出していた。
                    利用者に意味が無く、製品名の隣に読めない語が並ぶのは信頼を損なう */}
                <div className="text-gray-400 text-sm md:text-base tracking-wide">
                    型枠工事の数量を拾うソフト
                </div>
            </div>

            {/* Loading Indicator */}
            <div className="absolute bottom-12 md:bottom-20 left-0 right-0 flex justify-center">
                <div className="font-mono text-xs text-blue-400/80 h-6 flex items-center min-w-[200px]">
                    <span className="mr-2 text-blue-600">❯</span>
                    <span>{loadingText}</span>
                    <span className="animate-cursor ml-1 h-4 w-2 block" />
                </div>
            </div>
        </div>
    );
}
