'use client';

import React, { useEffect, useRef, useState } from 'react';
import { DrawingLevel, drawingLevel, drawingLevelUrl } from '@/utils/drawingImageLevel';

interface Props {
    src: string;
    alt: string;
    className?: string;
    draggable?: boolean;
    /** 表示の大きさが変わる時に変わる値（拡大率など）。変わって落ち着いたら、合う段を選び直す */
    viewKey: string | number;
    onLoad: (image: HTMLImageElement) => void;
    onError: () => void;
}

/** 拡大が止まったと見なすまでの時間。途中の段を取りに行かない */
export const SETTLE_MS = 200;

/**
 * 図面の画像。1 段目（全体用）をいつも下に置き、大きく表示している間だけ、
 * 表示の大きさに合う細かい段を読み込めてから上に重ねる（待つ間も図面は見えている）。
 * 親は position を持つ、画像と同じ大きさの入れ物にする。
 */
export function DrawingImage(props: Props) {
    return <DrawingImageSource key={props.src} {...props} />;
}

function DrawingImageSource({ src, alt, className, draggable, viewKey, onLoad, onError }: Props) {
    const base = useRef<HTMLImageElement | null>(null);
    const [loaded, setLoaded] = useState(false);
    const [level, setLevel] = useState<DrawingLevel>(1);
    const [ready, setReady] = useState<DrawingLevel>(1);

    useEffect(() => {
        if (!loaded) return;
        const choose = () => {
            const image = base.current;
            if (!image) return;
            const shown = image.getBoundingClientRect();
            setLevel(drawingLevel(Math.max(shown.width, shown.height),
                Math.max(image.naturalWidth, image.naturalHeight), window.devicePixelRatio));
        };
        let timer = window.setTimeout(choose, SETTLE_MS);
        const onResize = () => { window.clearTimeout(timer); timer = window.setTimeout(choose, SETTLE_MS); };
        window.addEventListener('resize', onResize);
        return () => { window.clearTimeout(timer); window.removeEventListener('resize', onResize); };
    }, [loaded, viewKey]);

    return <>
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img ref={base} src={src} alt={alt} className={className} draggable={draggable}
            onLoad={event => { setLoaded(true); onLoad(event.currentTarget); }} onError={onError} />
        {/* 細かい段が読めなくても 1 段目が見えているので、失敗は出さない */}
        {level > 1 && (
            // eslint-disable-next-line @next/next/no-img-element
            <img key={level} src={drawingLevelUrl(src, level)} alt="" aria-hidden="true" draggable={false}
                data-drawing-level={level}
                className="pointer-events-none absolute inset-0 h-full w-full max-w-none"
                style={{ visibility: ready === level ? 'visible' : 'hidden' }}
                onLoad={() => setReady(level)} />
        )}
    </>;
}
