import { api } from '@/services/api';

type Box = number[];
type Grid = { 通り?: string; から?: string; まで?: string; 交点?: string[] };
type Position = { 頁?: number; bbox_紙pt?: Box; 通り芯の区間?: Grid | null };
type Formula = { 式: string; 値: number | null; 単位: string };
export type ReadingDiagnosis = { 項目: string; 段: string; 理由: string; 次の操作: string };
export type ReadingDiagnosisLocation = { 頁: number; 符号?: string };
export type UnlistedReadingDiagnosis = ReadingDiagnosis & {
    件数: number; 問いの番号?: string; 対応箇所の例?: ReadingDiagnosisLocation[];
};
export type ResultRow = {
    番号: string; 区分: string; 符号: string | null; 階: string | null; 状態: string;
    場所: Position | null;
    読んだ値: {
        名前: string; 値: string | number | null; 単位?: string; 出どころ?: string | null;
        根拠の位置?: Position | null; 記録の番号?: string; 問いの番号?: string; 決まらない理由?: string;
    }[];
    拾い方: { 項目: string; 採った扱い: string; 既定: boolean }[];
    数式: { 面積: Formula | null; 体積: Formula | null };
    決まらない理由: string[]; 先に答える問い: string[];
    読取診断?: ReadingDiagnosis[];
};
export type Question = {
    番号: string; 段: string; 問いの文: string; 理由: string; 入力の型: string;
    候補: unknown[]; 答えると決まる行: string[]; 状態: string; 答え: unknown;
    /** 管理者宛ての問い（門の判断など）は「管理」。画面からは答えない。 */
    宛て?: string;
    /** 数値・手拾い・線の対の行き先の問いに API が付ける画面の欄（単位・候補・要る欄）。 */
    答える欄?: AnswerField;
    見せる図: { 頁: number | null; 範囲_紙pt: Box | null; 印: Box[] } | null;
    // 流し直しで答えが受けられず開いたままの問いに付く（rerun.py）。
    前の答え?: string | AnswerFields; 答えの扱い?: { 結果: string; 理由: string | null };
};
export type Summary = {
    版: number; 原本の指紋: string; 作った版: string; 作った時刻: string;
    原図?: { 図面の番号: string; ファイル名: string };
    社内帳票?: { 取得可能: boolean; 理由: string | null };
    進み: { 段: string; 門: string; 決まった: number; 全部: number }[];
    行: ResultRow[]; 問い: Question[];
    数: {
        状態ごとの行: Record<string, number>; 区分ごとの行: Record<string, number>;
        面積: { 確定: number | null; 仮: number | null }; 開いている問い: number;
        束ねる前の開いている問い?: number; 今答えられる問い?: number; 上流の答え待ち?: number;
        人に聞く物ではない候補?: number; 判定できなかった問い?: number;
        候補の理由ごとの件数?: Record<string, number>;
        問いの文ごとの件数?: { 段: string; 問いの文: string; 件数: number; 一覧に入れた件数: number }[];
        行にしなかった記録: { 理由: string; 件数: number }[]; 多すぎる: unknown;
        AI判定の内訳?: Record<string, Record<string, number>>;
        部材ごとの未確認項目の件数?: Record<string, number>;
        読取診断の件数?: Record<string, number>;
        読取診断のある行?: number;
        行のない読取診断?: UnlistedReadingDiagnosis[];
    };
};

export type MemberCandidate = { 番号: string; 符号: string | null; 区分: string | null; 階: string | null };
export type AnswerField =
    | { 種類: '縮尺' | '高さ' | '厚さ'; 単位: string; 対象?: string; 決まり: string }
    | { 種類: '通り芯'; 使う: string; 使わない: string }
    | { 種類: '候補から選ぶ'; 候補: string[]; 案内: string }
    | { 種類: '手拾い'; 単位: string[]; 図番: string | null; 要る欄: ManualKey[]; 決まり: string }
    | { 種類: '線の行き先'; 部材: string; 対象外: string; 部材の候補: MemberCandidate[] | null }
    | { 種類: '階ごとの高さ'; 単位: string; 階: string[]; ほかの階: Record<string, number>; 決まり: string }
    | { 種類: '小口の辺'; 候補: string[]; 辺: EdgeOption[] }
    | { 種類: '読み直しの値'; 候補: { 番号: string; 値: unknown }[] }
    | { 種類: '審査'; 候補: string[] }
    | { 種類: '図の点'; 材料: PointMaterial }
    | { 種類: '足りない線'; 材料: GapMaterial }
    | { 種類: '外周'; 材料: OutlineMaterial }
    | { 種類: '未接続'; 理由: string };
/** 紙の pt の点 [x, y]。 */
export type PaperPoint = number[];
type PickBase = { 図の範囲_紙pt: number[]; 縮尺_mm_per_紙pt: number };
/** 第5段の支えの位置。交点の外も指せる問い（交点の外）と、四角の中を指す問い（四角_紙pt）がある。 */
export type PointMaterial = PickBase & {
    交点_紙pt: PaperPoint[]; 交点の名前?: (string | null)[]; 交点の許容_mm: number; 交点の確認_mm: number; 交点の外: boolean; 四角_紙pt: PaperPoint[][];
};
/** 第5段の輪郭の足りない線。両端は輪郭の開いた端、原線と種類は候補から選ぶ。 */
export type GapMaterial = PickBase & { 足りない辺_紙pt: PaperPoint[]; 原線の候補: number[]; 種類の候補: string[] };
/** 第6段の外周。頂点は外形の線の端。周長は通り芯の寸法の和（mm）。 */
export type OutlineMaterial = PickBase & {
    頂点: { 紙pt: PaperPoint; mm: number[] }[]; 周長の目安_mm: number | null; 周長の許容_mm: number;
};
/** 切り出しの画素と紙の pt の対応（API の X-Crop-Frame。q8_view.crop_frame の値）。 */
export type CropFrame = { box_pt: number[]; scale_px_per_pt: number; origin_px: number[]; size_px: number[] };
export type EdgeOption = { 番号: string; 辺: number[][]; 接する物: string | null; 接する部材の候補: string[] };
export type ManualKey = '数量' | '単位' | '図番' | '計算式' | '通り' | '切り出し';

/**
 * 一欄の文字（I1・I3 の候補）か、型ごとの欄（I6 の選んだ・理由、I3 の自由記入の選んだ・文字、
 * 線の対の行き先の選んだ・部材の番号・文字、手拾いの数量・単位・図番・計算式・通り・切り出し）。
 */
export type AnswerFields = {
    選んだ?: string; 理由?: string; 文字?: string; 部材の番号?: string;
    辺?: string; 接する部材?: string; 候補の番号?: string; 階ごと?: Record<string, string>;
    点_紙pt?: PaperPoint; 辺_紙pt?: PaperPoint[]; 外周_紙pt?: PaperPoint[]; 原線?: string; 周長_mm?: string; 確かめた?: string;
}
    & Partial<Record<ManualKey, string>>;
export type AnswerPayload = { answer: string; fields?: never } | { fields: AnswerFields; answer?: never };

function cropFrame(text: string): CropFrame | null {
    try {
        const frame = JSON.parse(text) as CropFrame;
        const numbers = (values: unknown, n: number) => Array.isArray(values) && values.length === n
            && values.every(v => typeof v === 'number' && Number.isFinite(v));
        return numbers(frame.box_pt, 4) && numbers(frame.origin_px, 2) && numbers(frame.size_px, 2)
            && typeof frame.scale_px_per_pt === 'number' && frame.scale_px_per_pt > 0 ? frame : null;
    } catch {
        return null;
    }
}

/** 切り出しの画素 → 紙の pt（q8_view.paper_of と同じ式）。 */
export function paperOf(frame: CropFrame, pixel: number[]): PaperPoint {
    return [0, 1].map(i => (frame.origin_px[i] + pixel[i]) / frame.scale_px_per_pt);
}

/** 紙の pt → 切り出しの画素（q8_view.pixel_of と同じ式）。 */
export function pixelOf(frame: CropFrame, point: PaperPoint): number[] {
    return [0, 1].map(i => point[i] * frame.scale_px_per_pt - frame.origin_px[i]);
}

const base = (projectId: string) => `/api/projects/${encodeURIComponent(projectId)}/reading-v2-view`;
export type ReadingConnection = {
    status: 'idle' | 'pending' | 'running' | 'completed' | 'failed';
    drawing_id: string | null;
    message: string;
};
export type ReadingVersion = { fingerprint: string; revision: number };
export type ReadingReportFormat = 'xlsx' | 'pdf';
export const readingV2ViewApi = {
    async getConnection(projectId: string) {
        return (await api.get<ReadingConnection>(`${base(projectId)}/connection`, { timeout: 10000 })).data;
    },
    async connect(projectId: string, drawingId: string) {
        return (await api.post<ReadingConnection>(`${base(projectId)}/connect`, { drawing_id: drawingId })).data;
    },
    async getSummary(projectId: string) {
        return (await api.get<Summary>(base(projectId))).data;
    },
    async getCrop(projectId: string, kind: 'rows' | 'questions', number: string, fingerprint: string, revision: number) {
        const url = `${base(projectId)}/${kind}/${encodeURIComponent(number)}/crop`;
        return (await api.get<Blob>(url, { params: { fingerprint, revision }, responseType: 'blob' })).data;
    },
    /** 図の上で指す問いの切り出し。画素を紙の pt に直す材料（X-Crop-Frame）も返す。 */
    async getCropWithFrame(projectId: string, number: string, fingerprint: string, revision: number) {
        const url = `${base(projectId)}/questions/${encodeURIComponent(number)}/crop`;
        const response = await api.get<Blob>(url, { params: { fingerprint, revision }, responseType: 'blob' });
        const header = response.headers?.['x-crop-frame'];
        return { blob: response.data, frame: typeof header === 'string' ? cropFrame(header) : null };
    },
    async saveAnswer(projectId: string, number: string, body: { fingerprint: string; revision: number } & AnswerPayload) {
        return (await api.post<Summary>(`${base(projectId)}/questions/${encodeURIComponent(number)}/answer`, body)).data;
    },
    // 流し直しの状態に、流し直しの元が使えるか（使えない理由）を添えて返す
    async getRerun(projectId: string): Promise<RerunState> {
        const body = (await api.get<RerunBody>(`${base(projectId)}/rerun`)).data;
        return { ...body.流し直し, 流し直しの元: body.流し直しの元 };
    },
    async startRerun(projectId: string, version?: ReadingVersion): Promise<RerunState> {
        const body = (await api.post<RerunBody>(`${base(projectId)}/rerun`, version)).data;
        return { ...body.流し直し, 流し直しの元: body.流し直しの元 };
    },
    async downloadReport(projectId: string, format: ReadingReportFormat, version: ReadingVersion, signal: AbortSignal) {
        const mime = format === 'pdf' ? 'application/pdf' : 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';
        const { data } = await api.get<Blob>(`${base(projectId)}/report/${format}`, { params: version, responseType: 'blob', signal });
        if (!data.size || data.type.toLowerCase().split(';')[0] !== mime) {
            throw new Error('帳票ファイルを受け取れませんでした。');
        }
        return data;
    },
};

type AnswerNote = { 番号: string; 答え?: string | AnswerFields; 理由: string | null };
export type RerunSource = { 使える: boolean; 理由: string | null };
type RerunBody = { 流し直し: RerunState; 流し直しの元?: RerunSource };
export type RerunState = {
    状態: '未実行' | '流し直し中' | '済' | '失敗';
    /** 流し直しの元が使えるか。無い・消えた時は理由を持つ（画面はボタンを止めて理由を出す） */
    流し直しの元?: RerunSource;
    始めた時刻?: string | null; 終えた時刻?: string | null; 流す段?: string | null; 理由?: string | null;
    直せなかった答え?: AnswerNote[];
    'AI の答えが無い問い'?: string[];
    結果?: {
        前の版: number; 新しい版: number;
        閉じた問い: AnswerNote[]; 開いたままの答え: AnswerNote[]; 確認待ちの答え: AnswerNote[]; 確かめられない答え: AnswerNote[];
        前の一覧に無かった問い: { 件数: number; 番号: string[]; うち管理者宛て?: number; 前の一覧が上限で切れていた: boolean };
        開いている問い: { 前: number | null; 後: number | null };
        管理者宛ての問い?: { 前: number; 後: number };
    };
};
