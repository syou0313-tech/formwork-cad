/**
 * JW_CAD Integration Patch for FabricCanvas
 * 
 * This file adds JW_CAD operation support to FabricCanvas.
 * Apply this after line 150 in FabricCanvas.tsx
 */

// Add this useEffect after other initialization useEffects (around line 150-200)

// JW_CAD操作の統合
useEffect(() => {
    const canvas = canvasEl.current;
    if (!canvas) return;

    // 右クリックメニューを無効化（JW_CAD風）
    const handleContextMenu = (e: MouseEvent) => {
        e.preventDefault();
        return false;
    };

    canvas.addEventListener('contextmenu', handleContextMenu);

    return () => {
        canvas.removeEventListener('contextmenu', handleContextMenu);
    };
}, []);

// JW_CADイベントリスナー
useEffect(() => {
    // JW_CADジェスチャーイベントのリスナー
    const handleJwCadGesture = (e: CustomEvent) => {
        const { type, start, end } = e.detail;
        const fabricCanvas = fabricCanvasRef.current;
        if (!fabricCanvas) return;

        switch (type) {
            case 'ZOOM_ALL':
                // 全体表示
                fabricCanvas.setViewportTransform([1, 0, 0, 1, 0, 0]);
                setZoom(1);
                if (onZoomChange) onZoomChange(1);
                break;

            case 'ZOOM_OUT':
                // ズームアウト
                const newZoom = Math.max(0.1, zoom * 0.8);
                const center = fabricCanvas.getCenter();
                fabricCanvas.zoomToPoint(new Point(center.left, center.top), newZoom);
                setZoom(newZoom);
                if (onZoomChange) onZoomChange(newZoom);
                break;

            case 'ZOOM_PREV':
                // 前の倍率（実装例：1.0に戻す）
                fabricCanvas.setViewportTransform([1, 0, 0, 1, 0, 0]);
                setZoom(1);
                if (onZoomChange) onZoomChange(1);
                break;

            case 'ZOOM_WIN':
                // 窓拡大（範囲選択でズーム）
                if (start && end) {
                    const rect = {
                        left: Math.min(start.x, end.x),
                        top: Math.min(start.y, end.y),
                        width: Math.abs(end.x - start.x),
                        height: Math.abs(end.y - start.y)
                    };

                    // 範囲に合わせてズーム
                    const canvasWidth = fabricCanvas.getWidth();
                    const canvasHeight = fabricCanvas.getHeight();
                    const zoomX = canvasWidth / rect.width;
                    const zoomY = canvasHeight / rect.height;
                    const newZoom = Math.min(zoomX, zoomY) * 0.9; // 90%にして余白を残す

                    fabricCanvas.setViewportTransform([
                        newZoom, 0, 0, newZoom,
                        -rect.left * newZoom,
                        -rect.top * newZoom
                    ]);
                    setZoom(newZoom);
                    if (onZoomChange) onZoomChange(newZoom);
                }
                break;
        }
    };

    // JW_CADクリックイベントのリスナー
    const handleJwCadClick = (e: CustomEvent) => {
        const { type, position, snapPoint } = e.detail;
        const fabricCanvas = fabricCanvasRef.current;
        if (!fabricCanvas) return;

        // 現在のツールに応じて処理
        if (tool === 'polygon' || tool === 'rectangle') {
            const point = snapPoint || position;

            // スナップポイントを視覚的に表示
            if (type === 'RIGHT_SNAP' && snapPoint) {
                // 赤い□マーカーを表示（JW_CAD風）
                const marker = new Rect({
                    left: snapPoint.x - 5,
                    top: snapPoint.y - 5,
                    width: 10,
                    height: 10,
                    fill: 'transparent',
                    stroke: 'red',
                    strokeWidth: 2,
                    selectable: false,
                    evented: false
                });
                fabricCanvas.add(marker);

                // 0.5秒後にマーカーを削除
                setTimeout(() => {
                    fabricCanvas.remove(marker);
                    fabricCanvas.renderAll();
                }, 500);
            }

            // ポイントを現在の図形に追加（既存のロジックを使用）
            // この部分は既存のFabricCanvasのポリゴン描画ロジックと統合
        }
    };

    window.addEventListener('jwcad:gesture', handleJwCadGesture as EventListener);
    window.addEventListener('jwcad:click', handleJwCadClick as EventListener);

    return () => {
        window.removeEventListener('jwcad:gesture', handleJwCadGesture as EventListener);
        window.removeEventListener('jwcad:click', handleJwCadClick as EventListener);
    };
}, [zoom, tool, onZoomChange]);

// Export this code to be added to FabricCanvas.tsx
