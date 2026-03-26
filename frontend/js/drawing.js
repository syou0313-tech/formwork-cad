/**
 * drawing.js
 * 型枠パネル割付図の描画と計算を担当するモジュール
 */

export const drawing = {
    // 定数: パネル規格 (幅 x 高さ) mm
    PANEL_SIZES: [
        { w: 600, h: 1800, color: '#e2e8f0', border: '#64748b' }, // 2x6 (サブロク)
        { w: 600, h: 1500, color: '#e2e8f0', border: '#64748b' },
        { w: 600, h: 1200, color: '#e2e8f0', border: '#64748b' },
        { w: 600, h: 900, color: '#e2e8f0', border: '#64748b' },
        { w: 300, h: 1800, color: '#cbd5e1', border: '#64748b' },
        { w: 300, h: 1500, color: '#cbd5e1', border: '#64748b' },
        { w: 300, h: 1200, color: '#cbd5e1', border: '#64748b' },
        { w: 300, h: 900, color: '#cbd5e1', border: '#64748b' },
        // ベニヤ (最大サイズとして扱う)
        { w: 900, h: 1800, color: '#fef08a', border: '#ca8a04', name: 'ベニヤ' }
    ],

    // Canvasの初期化
    initCanvas(canvasId, containerId) {
        const canvas = document.getElementById(canvasId);
        const container = document.getElementById(containerId);
        if (!canvas || !container) return null;

        // コンテナのサイズに合わせる
        canvas.width = container.clientWidth;
        canvas.height = container.clientHeight || 400;

        return {
            canvas,
            ctx: canvas.getContext('2d'),
            scale: 1.0,
            offsetX: 20,
            offsetY: 20
        };
    },

    // 割付計算ロジック (簡易Greedy法)
    // 単純化のため、縦張り(Vertical)を基本とする
    calculateLayout(width, height) {
        const panels = [];
        let currentX = 0;
        let currentY = 0;

        // mm単位で処理
        const W = width * 1000;
        const H = height * 1000;

        // 列ごとに処理
        while (currentX < W) {
            let colWidth = 600; // 基本幅
            // 残り幅が600未満なら300を試す、それも無理なら端数
            let remainingW = W - currentX;

            if (remainingW < 600) {
                if (remainingW >= 300) {
                    colWidth = 300;
                } else {
                    colWidth = remainingW;
                }
            }

            // この列の高さを埋める
            currentY = 0;
            while (currentY < H) {
                let remainingH = H - currentY;
                let panelH = 1800; // 基本高さ

                // 高さが収まる最大の規格を探す
                // (簡易実装: 1800, 1500, 1200, 900 の順)
                if (remainingH < 1800) {
                    if (remainingH >= 1500) panelH = 1500;
                    else if (remainingH >= 1200) panelH = 1200;
                    else if (remainingH >= 900) panelH = 900;
                    else panelH = remainingH; // 端数
                }

                // パネル追加
                panels.push({
                    x: currentX,
                    y: currentY,
                    w: colWidth,
                    h: panelH,
                    type: this.determinePanelType(colWidth, panelH)
                });

                currentY += panelH;
            }

            currentX += colWidth;
        }

        return { width: W, height: H, panels };
    },

    determinePanelType(w, h) {
        // 標準サイズか判定
        const isStandard = this.PANEL_SIZES.some(p => p.w === w && p.h === h && !p.name);
        if (isStandard) return 'standard';

        // ベニヤサイズ内か
        if (w <= 900 && h <= 1800) return 'plywood'; // ベニヤ
        return 'custom'; // その他
    },

    // 描画実行
    drawLayout(ctx, layoutData, canvasWidth, canvasHeight) {
        // 背景クリア
        ctx.fillStyle = '#ffffff';
        ctx.fillRect(0, 0, canvasWidth, canvasHeight);

        // スケール計算 (余白を持たせる)
        const padding = 40;
        const drawAreaW = canvasWidth - (padding * 2);
        const drawAreaH = canvasHeight - (padding * 2);

        const scaleX = drawAreaW / layoutData.width;
        const scaleY = drawAreaH / layoutData.height;
        const scale = Math.min(scaleX, scaleY); // アスペクト比維持

        // センタリング
        const offsetX = padding + (drawAreaW - (layoutData.width * scale)) / 2;
        const offsetY = padding + (drawAreaH - (layoutData.height * scale)) / 2;

        // 全体枠
        ctx.strokeStyle = '#000000';
        ctx.lineWidth = 2;
        ctx.strokeRect(offsetX, offsetY, layoutData.width * scale, layoutData.height * scale);

        // 各パネル描画
        layoutData.panels.forEach(p => {
            const px = offsetX + p.x * scale;

            // 座標系: 建築図面は左下が原点だが、Canvasは左上が原点
            // ここでは簡易的に「上から下」へ張り付けることとする（施工順序とは異なる場合がある）
            const py = offsetY + (layoutData.height - p.y - p.h) * scale; // 下から積み上げに変更

            const pw = p.w * scale;
            const ph = p.h * scale;

            // 色設定
            if (p.type === 'standard') {
                ctx.fillStyle = '#e2e8f0';
                ctx.strokeStyle = '#64748b';
            } else if (p.type === 'plywood') {
                ctx.fillStyle = '#fef08a'; // 黄色（ベニヤ）
                ctx.strokeStyle = '#ca8a04';
            } else {
                ctx.fillStyle = '#fecaca'; // 赤（規格外）
                ctx.strokeStyle = '#dc2626';
            }

            ctx.fillRect(px, py, pw, ph);
            ctx.strokeRect(px, py, pw, ph);

            // 寸法文字 (小さすぎるときは描画しない)
            if (pw > 20 && ph > 10) {
                ctx.fillStyle = '#1e293b';
                ctx.font = '10px sans-serif';
                ctx.textAlign = 'center';
                ctx.textBaseline = 'middle';
                // 簡略表示 (例: 1800)
                if (pw > 40) {
                    ctx.fillText(`${p.w}x${p.h}`, px + pw / 2, py + ph / 2);
                }
            }
        });

        // 全体寸法線 (簡易)
        this.drawDimensions(ctx, offsetX, offsetY, layoutData.width * scale, layoutData.height * scale, layoutData.width, layoutData.height);
    },

    drawDimensions(ctx, x, y, w, h, realW, realH) {
        ctx.strokeStyle = '#000000';
        ctx.lineWidth = 1;
        ctx.fillStyle = '#000000';
        ctx.font = '12px sans-serif';

        // 横寸法 (下)
        const margin = 10;
        const lineY = y + h + margin;
        ctx.beginPath();
        ctx.moveTo(x, y + h);
        ctx.lineTo(x, lineY + 5);
        ctx.moveTo(x + w, y + h);
        ctx.lineTo(x + w, lineY + 5);
        ctx.moveTo(x, lineY);
        ctx.lineTo(x + w, lineY);
        ctx.stroke();
        ctx.textAlign = 'center';
        ctx.fillText(`${Math.round(realW)}`, x + w / 2, lineY + 15);

        // 縦寸法 (左)
        const lineX = x - margin;
        ctx.beginPath();
        ctx.moveTo(x, y);
        ctx.lineTo(lineX - 5, y);
        ctx.moveTo(x, y + h);
        ctx.lineTo(lineX - 5, y + h);
        ctx.moveTo(lineX, y);
        ctx.lineTo(lineX, y + h);
        ctx.stroke();
        ctx.textAlign = 'right';
        ctx.textBaseline = 'middle';
        ctx.fillText(`${Math.round(realH)}`, lineX - 10, y + h / 2);
    }
};
