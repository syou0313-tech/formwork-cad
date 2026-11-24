/**
 * 2D 画面の方眼・通り芯・部材の線・名前の描き方（表示だけ。数量の計算には使わない）。
 *
 * - 線の太さ・破線・字は、拡大しても画面で同じ大きさにする（px＝画面の画素で持ち、拡大率で割って Fabric に渡す）。
 * - 方眼・通り芯・名前は Fabric の部品にせず、描くたびに今の見えている範囲だけを画素に合わせて描く
 *   （動かすたびに線を作り直さない。線が画素の境目にまたがってにじまない）。
 * - 部材は「床が一番下、そのほかは大きい物から」の順に、下の色が混ざらない塗りで描く。
 */
import type { FabricObject, Text } from 'fabric';
import {
    CANVAS_BACKGROUND_COLOR,
    GRID_AXIS_COLOR_X,
    GRID_AXIS_COLOR_Y,
    GRID_LINE_COLOR,
    GRID_MAJOR_LINE_COLOR,
    SELECTION_STROKE_COLOR,
    SELECTION_STROKE_WIDTH,
} from '@/components/canvas/constants';

interface XY { x: number; y: number }
interface Box extends XY { w: number; h: number }

/** 今の見え方。width・height は画面の大きさ（CSS の画素）、ratio は表示の倍率（devicePixelRatio） */
export interface PlanView { zoom: number; offsetX: number; offsetY: number; width: number; height: number; ratio: number }

/** 画面の画素で決めた大きさ。anchor は「この点（図面の座標）から画面で dx, dy 離す」 */
export interface ScreenPx {
    strokeWidth?: number;
    dash?: [number, number];
    radius?: number;
    fontSize?: number;
    anchor?: { x: number; y: number; dx: number; dy: number };
}

export const LABEL_FONT_PX = 12;
export const AXIS_FONT_PX = 13;
export const MEASURE_FONT_PX = 14;
const HALO_COLOR = 'rgba(10,10,15,0.85)';
const LABEL_COLOR = '#e5e7eb';
const AXIS_LINE_COLOR = '#7c8aa0';
const AXIS_LABEL_COLOR = '#cbd5e1';

/** 画面の文字と同じ書体（canvas の文字は何も指定しないと Times 系になる） */
export function screenFont(): string {
    return (typeof document !== 'undefined' && getComputedStyle(document.body).fontFamily) || 'sans-serif';
}

// ---- 方眼 ----

const GRID_STEPS = [1, 5, 10, 50, 100, 500, 1000];
const MIN_GRID_GAP = 20;

/** 方眼の間隔（m）。画面で 20 画素を下回らない一番細かい目盛り */
export function gridStepMeters(pixelsPerMeter: number): number {
    return GRID_STEPS.find(step => step * pixelsPerMeter >= MIN_GRID_GAP) ?? GRID_STEPS[GRID_STEPS.length - 1];
}

/** 線の太さ（実際の画素）と、線を画素の真ん中に乗せる位置 */
const lineWidthFor = (ratio: number, css = 1) => Math.max(1, Math.round(css * ratio));
const snap = (css: number, ratio: number, lineWidth: number) => Math.round(css * ratio) + (lineWidth % 2) / 2;

type GridLine = { at: number; kind: 'axis' | 'major' | 'minor' };

/** 画面に入る方眼の線の位置（実際の画素）。原点の線から数えるので、どの目盛りでも原点に線が入る */
export function gridLines(view: PlanView, scale: number, origin: XY) {
    const lineWidth = lineWidthFor(view.ratio);
    const step = gridStepMeters(scale * view.zoom);
    const major = (GRID_STEPS[GRID_STEPS.indexOf(step) + 1] ?? step * 5) / step;
    const along = (offset: number, start: number, length: number): GridLine[] => {
        const gap = step * scale * view.zoom;
        const first = offset + start * view.zoom;
        const lines: GridLine[] = [];
        for (let i = Math.ceil(-first / gap); first + i * gap <= length; i += 1) {
            lines.push({
                at: snap(first + i * gap, view.ratio, lineWidth),
                kind: i === 0 ? 'axis' : i % major === 0 ? 'major' : 'minor',
            });
        }
        return lines;
    };
    return {
        lineWidth,
        vertical: along(view.offsetX, origin.x, view.width),
        horizontal: along(view.offsetY, origin.y, view.height),
    };
}

/** 以下の draw… は、変換なし（実際の画素）の ctx に描く */
export function drawGrid(ctx: CanvasRenderingContext2D, view: PlanView, scale: number, origin: XY): void {
    const { lineWidth, vertical, horizontal } = gridLines(view, scale, origin);
    const right = view.width * view.ratio, bottom = view.height * view.ratio;
    ctx.lineWidth = lineWidth;
    for (const kind of ['minor', 'major', 'axis'] as const) {
        for (const [lines, axisColor] of [[vertical, GRID_AXIS_COLOR_Y], [horizontal, GRID_AXIS_COLOR_X]] as const) {
            ctx.strokeStyle = kind === 'axis' ? axisColor : kind === 'major' ? GRID_MAJOR_LINE_COLOR : GRID_LINE_COLOR;
            ctx.beginPath();
            for (const line of lines) {
                if (line.kind !== kind) continue;
                if (lines === vertical) { ctx.moveTo(line.at, 0); ctx.lineTo(line.at, bottom); }
                else { ctx.moveTo(0, line.at); ctx.lineTo(right, line.at); }
            }
            ctx.stroke();
        }
    }
}

// ---- 部材 ----

const FLOOR_TYPES = new Set(['SLB', 'DOM']);
const FLOOR_FILL = 0.22, MEMBER_FILL = 0.34, SELECTED_FILL = 0.6;

const hex = (value: number) => Math.round(value).toString(16).padStart(2, '0');

/** base の上に color を share だけ重ねた色 */
export function mixColors(base: string, color: string, share: number): string {
    const at = (c: string, i: number) => parseInt(c.slice(i, i + 2), 16);
    return `#${[1, 3, 5].map(i => hex(at(base, i) * (1 - share) + at(color, i) * share)).join('')}`;
}

export interface MemberStyleInput {
    color: string;
    type: string;
    selected: boolean;
    /** false の時は透かす（全階の表示・背景に図面がある時） */
    opaque: boolean;
    isAnchor?: boolean;
    integrity?: string;
}

export function memberStyle({ color, type, selected, opaque, isAnchor, integrity }: MemberStyleInput) {
    const share = selected ? SELECTED_FILL : FLOOR_TYPES.has(type) ? FLOOR_FILL : MEMBER_FILL;
    const style = {
        fill: opaque ? mixColors(CANVAS_BACKGROUND_COLOR, color, share) : `${color}${hex(share * 255)}`,
        stroke: color,
        opacity: 1,
        px: { strokeWidth: 1.5 } as ScreenPx,
    };
    if (isAnchor) Object.assign(style, { stroke: '#f59e0b', px: { strokeWidth: 4 } });
    if (integrity === 'WARNING') Object.assign(style, { stroke: '#ef4444', px: { strokeWidth: 3, dash: [5, 5] } });
    else if (integrity === 'IGNORED') Object.assign(style, { stroke: '#555555', opacity: 0.3 });
    if (selected) Object.assign(style, { stroke: SELECTION_STROKE_COLOR, px: { strokeWidth: SELECTION_STROKE_WIDTH } });
    return style;
}

/** 床を一番下に、そのほかは大きい物から（小さい部材がほかの部材に隠れず、押して選べる） */
export function drawOrder<T extends { type: string }>(items: T[], area: (item: T) => number): T[] {
    const layer = (item: T) => (FLOOR_TYPES.has(item.type) ? 0 : 1);
    return [...items].sort((a, b) => layer(a) - layer(b) || area(b) - area(a));
}

export type ScreenSized = FabricObject & { px?: ScreenPx };

/** 画面の画素で決めた大きさを、今の拡大率での図面の大きさにして入れる */
export function applyScreenStyle(object: ScreenSized, zoom: number): void {
    const { px } = object;
    if (!px) return;
    object.set({
        ...(px.strokeWidth !== undefined && { strokeWidth: px.strokeWidth / zoom }),
        ...(px.radius !== undefined && { radius: px.radius / zoom }),
        ...(px.fontSize !== undefined && { fontSize: px.fontSize / zoom }),
        ...(px.anchor && { left: px.anchor.x + px.anchor.dx / zoom, top: px.anchor.y + px.anchor.dy / zoom }),
        strokeDashArray: px.dash ? px.dash.map(v => v / zoom) : null,
    });
    if (px.fontSize !== undefined) (object as unknown as Text).initDimensions();
    object.setCoords();
}

export function refreshScreenStyles(objects: ScreenSized[], zoom: number): void {
    objects.forEach(object => applyScreenStyle(object, zoom));
}

// ---- 名前 ----

export interface LabelItem {
    id: string;
    text: string;
    type: string;
    /** 画面での外接の四角 */
    box: Box;
    /** 画面での頂点（四角でない部材の時に、名前を部材の中に置くため） */
    points?: XY[];
    selected: boolean;
}
export interface PlacedLabel { id: string; text: string; x: number; y: number; vertical: boolean; selected: boolean }

const overlaps = (a: Box, b: Box) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h;

function intersect(a: Box, b: Box): Box | null {
    const x = Math.max(a.x, b.x), y = Math.max(a.y, b.y);
    const w = Math.min(a.x + a.w, b.x + b.w) - x, h = Math.min(a.y + a.h, b.y + b.h) - y;
    return w > 0 && h > 0 ? { x, y, w, h } : null;
}

/** 多角形の中の点。四角なら真ん中。鍵形では、横に切った一番長い所の真ん中 */
export function interiorPoint(points: XY[], box: Box): XY {
    const center = { x: box.x + box.w / 2, y: box.y + box.h / 2 };
    let best = { length: 0, point: center };
    for (const share of [0.5, 0.25, 0.75]) {
        const y = box.y + box.h * share;
        const cuts = points.flatMap((a, i) => {
            const b = points[(i + 1) % points.length];
            return (a.y <= y) === (b.y <= y) ? [] : [a.x + ((y - a.y) / (b.y - a.y)) * (b.x - a.x)];
        }).sort((p, q) => p - q);
        for (let i = 0; i + 1 < cuts.length; i += 2) {
            if (share === 0.5 && cuts[i] <= center.x && center.x <= cuts[i + 1]) return center;
            if (cuts[i + 1] - cuts[i] > best.length) best = { length: cuts[i + 1] - cuts[i], point: { x: (cuts[i] + cuts[i + 1]) / 2, y } };
        }
    }
    return best.point;
}

/** 名前の入る部材にだけ、重ならないように置く。選んだ部材 → 床でない部材（大きい順）→ 床 の順に場所を取る */
export function placeLabels(items: LabelItem[], area: { width: number; height: number }, measure: (text: string) => number,
    occupied: Box[] = []): PlacedLabel[] {
    const screen = { x: 0, y: 0, w: area.width, h: area.height };
    const taken = [...occupied];
    const placed: PlacedLabel[] = [];
    const rank = (i: LabelItem) => (i.selected ? 0 : FLOOR_TYPES.has(i.type) ? 2 : 1);
    const ordered = [...items].sort((a, b) => rank(a) - rank(b) || b.box.w * b.box.h - a.box.w * a.box.h);
    for (const item of ordered) {
        const visible = item.text && intersect(item.box, screen);
        if (!visible) continue;
        const length = measure(item.text) + 6, height = LABEL_FONT_PX + 4;
        const vertical = length > visible.w || (visible.h > visible.w && visible.w < height && length <= visible.h);
        if (length > (vertical ? visible.h : visible.w)) continue;
        const whole = visible.w === item.box.w && visible.h === item.box.h;
        const { x, y } = whole && item.points && item.points.length > 4
            ? interiorPoint(item.points, item.box)
            : { x: visible.x + visible.w / 2, y: visible.y + visible.h / 2 };
        const [w, h] = vertical ? [height, length] : [length, height];
        const label = { x: x - w / 2, y: y - h / 2, w, h };
        if (taken.some(t => overlaps(t, label))) continue;
        taken.push(label);
        placed.push({ id: item.id, text: item.text, x, y, vertical, selected: item.selected });
    }
    return placed;
}

export function drawLabels(ctx: CanvasRenderingContext2D, labels: PlacedLabel[], ratio: number, font: string): void {
    ctx.font = `500 ${LABEL_FONT_PX * ratio}px ${font}`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.lineJoin = 'round';
    ctx.lineWidth = 3 * ratio;
    ctx.strokeStyle = HALO_COLOR;
    for (const label of labels) {
        ctx.save();
        ctx.translate(Math.round(label.x * ratio), Math.round(label.y * ratio));
        if (label.vertical) ctx.rotate(-Math.PI / 2);
        ctx.strokeText(label.text, 0, 0);
        ctx.fillStyle = label.selected ? '#ffffff' : LABEL_COLOR;
        ctx.fillText(label.text, 0, 0);
        ctx.restore();
    }
}

/** 選んだ部材の輪郭。ほかの部材の下にあっても見える */
export function drawSelectedOutlines(ctx: CanvasRenderingContext2D, outlines: XY[][], ratio: number): void {
    ctx.strokeStyle = SELECTION_STROKE_COLOR;
    ctx.lineWidth = SELECTION_STROKE_WIDTH * ratio;
    ctx.lineJoin = 'miter';
    for (const points of outlines) {
        ctx.beginPath();
        points.forEach((p, i) => (i ? ctx.lineTo(p.x * ratio, p.y * ratio) : ctx.moveTo(p.x * ratio, p.y * ratio)));
        ctx.closePath();
        ctx.stroke();
    }
}

// ---- 通り芯 ----

export interface PlanAxis { axis_type: string; label: string; coordinate: number }
interface AxisMark { vertical: boolean; at: number; label: { text: string; x: number; y: number; w: number; h: number } | null }

const AXIS_LABEL_HEIGHT = 22, AXIS_LABEL_MARGIN = 7;

/** 画面に入る通り芯の線の位置（実際の画素）と、画面の端に固定した名前の場所。近すぎる名前は重ねない */
export function axisMarks(axes: PlanAxis[], view: PlanView, scale: number, origin: XY, measure: (text: string) => number): AxisMark[] {
    const lineWidth = lineWidthFor(view.ratio);
    const taken: Box[] = [];
    return axes.flatMap(axis => {
        const vertical = axis.axis_type === 'X';
        const css = vertical
            ? (origin.x + axis.coordinate * scale) * view.zoom + view.offsetX
            : (origin.y - axis.coordinate * scale) * view.zoom + view.offsetY;
        if (css < 0 || css > (vertical ? view.width : view.height)) return [];
        const w = Math.max(AXIS_LABEL_HEIGHT, measure(axis.label) + 12);
        const x = vertical ? css : AXIS_LABEL_MARGIN + w / 2;
        const y = vertical ? AXIS_LABEL_MARGIN + AXIS_LABEL_HEIGHT / 2 : css;
        const box = { x: x - w / 2, y: y - AXIS_LABEL_HEIGHT / 2, w, h: AXIS_LABEL_HEIGHT };
        const free = axis.label && !taken.some(t => overlaps(t, box));
        if (free) taken.push(box);
        return [{ vertical, at: snap(css, view.ratio, lineWidth), label: free ? { text: axis.label, x, y, w, h: AXIS_LABEL_HEIGHT } : null }];
    });
}

export function drawAxisLines(ctx: CanvasRenderingContext2D, marks: AxisMark[], view: PlanView): void {
    const { ratio } = view;
    ctx.lineWidth = lineWidthFor(ratio);
    ctx.strokeStyle = AXIS_LINE_COLOR;
    ctx.setLineDash([14, 4, 3, 4].map(v => v * ratio));   // 一点鎖線
    ctx.beginPath();
    for (const { vertical, at } of marks) {
        if (vertical) { ctx.moveTo(at, 0); ctx.lineTo(at, view.height * ratio); }
        else { ctx.moveTo(0, at); ctx.lineTo(view.width * ratio, at); }
    }
    ctx.stroke();
    ctx.setLineDash([]);
}

export function drawAxisLabels(ctx: CanvasRenderingContext2D, marks: AxisMark[], ratio: number, font: string): void {
    ctx.font = `600 ${AXIS_FONT_PX * ratio}px ${font}`;
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.lineWidth = lineWidthFor(ratio);
    for (const { label } of marks) {
        if (!label) continue;
        ctx.beginPath();
        ctx.roundRect((label.x - label.w / 2) * ratio, (label.y - label.h / 2) * ratio, label.w * ratio, label.h * ratio, (label.h / 2) * ratio);
        ctx.fillStyle = '#161922';
        ctx.fill();
        ctx.strokeStyle = AXIS_LINE_COLOR;
        ctx.stroke();
        ctx.fillStyle = AXIS_LABEL_COLOR;
        ctx.fillText(label.text, label.x * ratio, label.y * ratio);
    }
}
