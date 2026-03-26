/**
 * キャンバスコンテナ
 * 2D/3Dキャンバスの共通ラッパー
 * ResizeObserver + 無限ループ防止
 */
'use client';

import { useRef, useEffect, useState, ReactNode } from 'react';
import { ResizeService } from '@/services/ResizeService';

interface CanvasContainerProps {
    children: (size: { width: number; height: number }) => ReactNode;
    className?: string;
}

export function CanvasContainer({ children, className = '' }: CanvasContainerProps) {
    const containerRef = useRef<HTMLDivElement>(null);
    const [size, setSize] = useState({ width: 0, height: 0 });

    useEffect(() => {
        const container = containerRef.current;
        if (!container) return;

        // ResizeServiceで監視（無限ループ防止済み）
        ResizeService.observe(container, (width, height) => {
            setSize({ width, height });
        });

        return () => {
            ResizeService.unobserve(container);
        };
    }, []);

    return (
        <div
            ref={containerRef}
            data-testid="canvas-container"
            className={`relative w-full h-full overflow-hidden ${className}`}
        >
            {size.width > 0 && size.height > 0 ? (
                children(size)
            ) : (
                <div data-testid="canvas-skeleton" className="canvas-skeleton w-full h-full" />
            )}
        </div>
    );
}
