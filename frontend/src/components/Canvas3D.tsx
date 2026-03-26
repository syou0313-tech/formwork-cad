/**
 * 3DキャンバスのDynamic Importラッパー
 * Three.jsはブラウザ環境専用のため、SSRを無効化する
 */
'use client';

import dynamic from 'next/dynamic';

const ThreeCanvas = dynamic(() => import('./ThreeCanvas'), {
    ssr: false,
    loading: () => (
        <div className="w-full h-full flex items-center justify-center bg-[#0a0a0f] text-gray-400">
            Loading 3D Engine...
        </div>
    ),
});

interface Canvas3DProps {
    width?: number;
    height?: number;
}

export const Canvas3D = (props: Canvas3DProps) => {
    return (
        <div className="w-full h-full">
            <CanvasContainer {...props} />
        </div>
    );
};

// サイズ監視用コンテナ
import { useEffect, useRef, useState } from 'react';
import { ResizeService } from '@/services/ResizeService';

const CanvasContainer = (props: Canvas3DProps) => {
    const containerRef = useRef<HTMLDivElement>(null);
    const [size, setSize] = useState({ width: 0, height: 0 });

    useEffect(() => {
        if (!containerRef.current) return;

        // 初回サイズ取得
        const { width, height } = containerRef.current.getBoundingClientRect();
        setSize({ width, height });

        // ResizeServiceに登録
        const cleanup = ResizeService.observe(containerRef.current, (width, height) => {
            setSize({ width, height });
        });

        return cleanup;
    }, []);

    // 親からサイズが渡された場合はそれを使用
    const displayWidth = props.width || size.width;
    const displayHeight = props.height || size.height;

    return (
        <div ref={containerRef} className="w-full h-full overflow-hidden bg-[#0a0a0f]">
            {displayWidth > 0 && displayHeight > 0 && (
                <ThreeCanvas width={displayWidth} height={displayHeight} />
            )}
        </div>
    );
};
