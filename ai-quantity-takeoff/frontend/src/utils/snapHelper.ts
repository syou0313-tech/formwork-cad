/**
 * Quadtree支援による高速スナップ機能
 * 
 * 数千本の線分がある図面で、マウス移動のたびに全オブジェクトとの距離計算を行うと、
 * ブラウザがフリーズする。Quadtreeを使って計算量を O(N) から O(log N) に削減する。
 */

/* eslint-disable */
const Quadtree = require('@timohausmann/quadtree-ts').default;

export interface SnapPoint {
    x: number;
    y: number;
    width: number;
    height: number;
    type: 'endpoint' | 'corner' | 'center' | 'midpoint';
    object?: any;
}

export class SnapHelper {
    private quadtree: any;
    private snapThreshold: number = 10; // px
    private canvasWidth: number;
    private canvasHeight: number;

    constructor(canvasWidth: number, canvasHeight: number, snapThreshold: number = 10) {
        this.canvasWidth = canvasWidth;
        this.canvasHeight = canvasHeight;
        this.snapThreshold = snapThreshold;

        // Quadtreeの初期化
        this.quadtree = new Quadtree({
            width: canvasWidth,
            height: canvasHeight,
            x: 0,
            y: 0
        });
    }

    /**
     * すべてのスナップ候補（線の端点、矩形の角など）をQuadtreeに登録
     */
    registerSnapPoints(objects: any[]) {
        // Quadtreeをクリア
        this.quadtree.clear();

        objects.forEach(obj => {
            if (obj.type === 'line') {
                // 線分の始点と終点を登録
                const x1 = obj.x1 || 0;
                const y1 = obj.y1 || 0;
                const x2 = obj.x2 || 0;
                const y2 = obj.y2 || 0;

                this.quadtree.insert({
                    x: x1,
                    y: y1,
                    width: 1,
                    height: 1,
                    type: 'endpoint',
                    object: obj
                });

                this.quadtree.insert({
                    x: x2,
                    y: y2,
                    width: 1,
                    height: 1,
                    type: 'endpoint',
                    object: obj
                });

                // 中点も登録
                const midX = (x1 + x2) / 2;
                const midY = (y1 + y2) / 2;
                this.quadtree.insert({
                    x: midX,
                    y: midY,
                    width: 1,
                    height: 1,
                    type: 'midpoint',
                    object: obj
                });

            } else if (obj.type === 'rect' || obj.type === 'rectangle') {
                // 矩形の4つの角を登録
                const left = obj.left || 0;
                const top = obj.top || 0;
                const width = obj.width || 0;
                const height = obj.height || 0;

                const corners = [
                    { x: left, y: top },
                    { x: left + width, y: top },
                    { x: left, y: top + height },
                    { x: left + width, y: top + height }
                ];

                corners.forEach(corner => {
                    this.quadtree.insert({
                        x: corner.x,
                        y: corner.y,
                        width: 1,
                        height: 1,
                        type: 'corner',
                        object: obj
                    });
                });

                // 中心点も登録
                const centerX = left + width / 2;
                const centerY = top + height / 2;
                this.quadtree.insert({
                    x: centerX,
                    y: centerY,
                    width: 1,
                    height: 1,
                    type: 'center',
                    object: obj
                });

            } else if (obj.type === 'polygon' || obj.type === 'polyline') {
                // ポリゴンの各頂点を登録
                const points = obj.points || [];
                points.forEach((point: any) => {
                    this.quadtree.insert({
                        x: point.x,
                        y: point.y,
                        width: 1,
                        height: 1,
                        type: 'endpoint',
                        object: obj
                    });
                });
            }
        });
    }

    /**
     * マウス位置に最も近いスナップポイントを検索
     */
    findNearestSnapPoint(mouseX: number, mouseY: number): SnapPoint | null {
        // マウス周辺の狭い範囲（Bounding Box）に含まれるポイントのみを取得
        const candidates = this.quadtree.retrieve({
            x: mouseX - this.snapThreshold,
            y: mouseY - this.snapThreshold,
            width: this.snapThreshold * 2,
            height: this.snapThreshold * 2
        });

        if (candidates.length === 0) return null;

        // 候補の中から最も近いポイントを選択
        let nearest: SnapPoint | null = null;
        let minDistance = this.snapThreshold;

        candidates.forEach((candidate: SnapPoint) => {
            const distance = Math.sqrt(
                Math.pow(candidate.x - mouseX, 2) +
                Math.pow(candidate.y - mouseY, 2)
            );

            if (distance < minDistance) {
                minDistance = distance;
                nearest = candidate;
            }
        });

        return nearest;
    }

    /**
     * スナップ閾値を更新
     */
    setSnapThreshold(threshold: number) {
        this.snapThreshold = threshold;
    }

    /**
     * Quadtreeをクリア
     */
    clear() {
        this.quadtree.clear();
    }
}
