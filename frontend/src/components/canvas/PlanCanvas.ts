/**
 * 2D の平面図のキャンバス。部材（Fabric の部品）の下に方眼、上に選んだ部材の輪郭・通り芯・名前を描く。
 * 方眼・通り芯・名前は部品にしないので、動かしたり拡大したりしても作り直しが要らない。
 */
import { Canvas, Point, Polygon, util, type FabricObject } from 'fabric';
import { coordinateService } from '@/services/CoordinateService';
import {
    AXIS_FONT_PX, LABEL_FONT_PX, axisMarks, drawAxisLabels, drawAxisLines, drawGrid, drawLabels, drawSelectedOutlines,
    placeLabels, refreshScreenStyles, screenFont,
    type LabelItem, type PlanAxis, type PlanView, type ScreenPx,
} from '@/utils/flatDrawing2D';

export interface PlanObject extends FabricObject {
    memberId?: string;
    memberType?: string;
    /** 画面に出す名前（符号） */
    label?: string;
    /** 画面の画素で決めた線・字の大きさ（拡大率が変わるたびに入れ直す） */
    px?: ScreenPx;
    isSelectedMember?: boolean;
    isOpening?: boolean;
    isMeasurement?: boolean;
    isEditing?: boolean;
}

export class PlanCanvas extends Canvas {
    axes: PlanAxis[] = [];
    private readonly font = screenFont();
    private readonly widths = new Map<string, number>();

    /** 拡大率が変わった時に、線と字を画面で同じ大きさに直す */
    refreshScreenStyles(): void {
        refreshScreenStyles(this.getObjects() as PlanObject[], this.getZoom());
    }

    _renderObjects(ctx: CanvasRenderingContext2D, objects: FabricObject[]): void {
        const view = this.view(), scale = coordinateService.getScale(), origin = coordinateService.getOrigin();
        this.inPixels(ctx, () => drawGrid(ctx, view, scale, origin));
        super._renderObjects(ctx, objects);
        this.inPixels(ctx, () => {
            const { items, outlines } = this.memberMarks();
            const marks = axisMarks(this.axes, view, scale, origin, text => this.measure(ctx, text, 600, AXIS_FONT_PX));
            drawAxisLines(ctx, marks, view);
            drawSelectedOutlines(ctx, outlines, view.ratio);
            const occupied = marks.flatMap(m => (m.label ? [{ x: m.label.x - m.label.w / 2, y: m.label.y - m.label.h / 2, w: m.label.w, h: m.label.h }] : []));
            const labels = placeLabels(items, view, text => this.measure(ctx, text, 500, LABEL_FONT_PX), occupied);
            drawLabels(ctx, labels, view.ratio, this.font);
            drawAxisLabels(ctx, marks, view.ratio, this.font);
        });
    }

    private view(): PlanView {
        const [zoom, , , , offsetX, offsetY] = this.viewportTransform;
        return { zoom, offsetX, offsetY, width: this.width, height: this.height, ratio: this.getRetinaScaling() };
    }

    private inPixels(ctx: CanvasRenderingContext2D, draw: () => void): void {
        ctx.save();
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        draw();
        ctx.restore();
    }

    private measure(ctx: CanvasRenderingContext2D, text: string, weight: number, size: number): number {
        const key = `${weight}/${size}/${text}`;
        let width = this.widths.get(key);
        if (width === undefined) {
            ctx.font = `${weight} ${size}px ${this.font}`;
            width = ctx.measureText(text).width;
            this.widths.set(key, width);
        }
        return width;
    }

    /** 部材の名前と、選んだ部材の輪郭の、画面での位置 */
    private memberMarks(): { items: LabelItem[]; outlines: Point[][] } {
        const items: LabelItem[] = [], outlines: Point[][] = [];
        for (const object of this.getObjects() as PlanObject[]) {
            if (!object.memberId) continue;
            const matrix = util.multiplyTransformMatrices(this.viewportTransform, object.calcTransformMatrix());
            const { width: w, height: h } = object;
            const corners = object instanceof Polygon
                ? object.points.map(p => new Point(p.x - object.pathOffset.x, p.y - object.pathOffset.y))
                : [new Point(-w / 2, -h / 2), new Point(w / 2, -h / 2), new Point(w / 2, h / 2), new Point(-w / 2, h / 2)];
            const points = corners.map(p => p.transform(matrix));
            const xs = points.map(p => p.x), ys = points.map(p => p.y);
            const x = Math.min(...xs), y = Math.min(...ys);
            items.push({
                id: object.memberId, text: object.label ?? '', type: object.memberType ?? '', points, selected: !!object.isSelectedMember,
                box: { x, y, w: Math.max(...xs) - x, h: Math.max(...ys) - y },
            });
            if (object.isSelectedMember) outlines.push(points);
        }
        return { items, outlines };
    }
}
