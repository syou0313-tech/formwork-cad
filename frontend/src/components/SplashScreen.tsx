'use client';

import { useEffect, useState } from 'react';

// Typing effect messages
const MESSAGES = [
    "Initializing core systems...",
    "Loading spatial modules...",
    "Calibrating extensive geometry...",
    "Establishing connection...",
    "System Ready."
];

export function SplashScreen({ minDisplayTime = 3000 }: { minDisplayTime?: number }) {
    const [isVisible, setIsVisible] = useState(true);
    const [isRemoved, setIsRemoved] = useState(false);
    const [loadingText, setLoadingText] = useState("");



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
                            Antigravity
                        </h1>
                    </div>
                    <span className="text-5xl md:text-7xl font-mono font-bold text-white opacity-80 select-none">CAD</span>
                </div>

                {/* Subtitle / Version */}
                <div className="flex items-center gap-3 text-gray-500 font-mono text-xs md:text-sm tracking-[0.2em] uppercase opacity-70">
                    <span>v2.0.0</span>
                    <span className="w-1 h-1 bg-gray-500 rounded-full" />
                    <span>Spatial Intelligence</span>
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
