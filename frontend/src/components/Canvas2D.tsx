/**
 * FabricCanvasラッパー
 * next/dynamic で SSR を無効化
 */
'use client';

import dynamic from 'next/dynamic';
import { CanvasContainer } from './CanvasContainer';

// SSR無効化 + ローディング表示
const FabricCanvasComponent = dynamic(
    () => import('./FabricCanvas'),
    {
        ssr: false,
        loading: () => (
            <div className="canvas-skeleton w-full h-full flex items-center justify-center">
                <span className="text-gray-400">キャンバスを読み込み中...</span>
            </div>
        ),
    }
);

export function Canvas2D() {
    return (
        <CanvasContainer>
            {({ width, height }) => (
                <FabricCanvasComponent width={width} height={height} />
            )}
        </CanvasContainer>
    );
}
