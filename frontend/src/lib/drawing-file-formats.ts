export type DrawingFileKind = 'ai' | 'dxf' | 'unsupported';

// 公開経路の中継の本文の上限（next.config.mjs の middlewareClientMaxBodySize）に合わせる
export const MAX_DRAWING_FILE_BYTES = 100 * 1024 * 1024;
export const MAX_JWW_FILE_BYTES = 64 * 1024 * 1024;

export const AI_DRAWING_FILE_ACCEPT = [
    '.pdf',
    '.png',
    '.jpg',
    '.jpeg',
    '.jfif',
    '.webp',
    '.bmp',
    '.tif',
    '.tiff',
    '.jww',
].join(',');

export const DRAWING_FILE_ACCEPT = `${AI_DRAWING_FILE_ACCEPT},.dxf`;
export const DXF_FILE_ACCEPT = '.dxf';

export const AI_DRAWING_FORMATS_LABEL = 'JWW、PDF、PNG、JPEG/JPG/JFIF、WebP、BMP、TIFF/TIF';
export const DRAWING_FORMATS_LABEL = `${AI_DRAWING_FORMATS_LABEL}、DXF`;
export const DXF_NO_MEMBERS_MESSAGE =
    'DXF内に取り込める閉じた部材形状が見つかりませんでした。レイヤーとポリラインを確認してください。';
export const DXF_REFRESH_FAILED_MESSAGE =
    'DXFの保存は完了しましたが、画面を更新できませんでした。同じファイルを再取込せず、ページを再読み込みして結果を確認してください。';

const AI_EXTENSIONS = new Set([
    'pdf', 'png', 'jpg', 'jpeg', 'jfif', 'webp', 'bmp', 'tif', 'tiff', 'jww',
]);

const CONVERSION_REQUIRED_EXTENSIONS = new Set(['dwg']);

function extensionOf(filename: string): string {
    const index = filename.lastIndexOf('.');
    return index >= 0 ? filename.slice(index + 1).toLowerCase() : '';
}

export function drawingFileKind(filename: string): DrawingFileKind {
    const extension = extensionOf(filename);
    if (extension === 'dxf') return 'dxf';
    if (AI_EXTENSIONS.has(extension)) return 'ai';
    return 'unsupported';
}

export function drawingFileValidationError(
    file: Pick<File, 'name' | 'size'>,
    options: { allowDxf?: boolean } = {},
): string | null {
    const { allowDxf = true } = options;
    const extension = extensionOf(file.name);
    const kind = drawingFileKind(file.name);

    if (CONVERSION_REQUIRED_EXTENSIONS.has(extension)) {
        return 'DWGは直接取り込めません。CADからDXF（部材の直接取込）かPDF（AI読取）へ書き出してください。';
    }
    if (kind === 'unsupported' || (!allowDxf && kind === 'dxf')) {
        const formats = allowDxf ? DRAWING_FORMATS_LABEL : AI_DRAWING_FORMATS_LABEL;
        return `「${file.name}」は対応していません。対応形式: ${formats}`;
    }
    if (file.size === 0) {
        return '空のファイルは取り込めません。元ファイルを書き出し直してから選択してください。';
    }
    if (extension === 'jww' && file.size > MAX_JWW_FILE_BYTES) {
        return `JWWファイルが大きすぎます。${Math.floor(MAX_JWW_FILE_BYTES / 1024 / 1024)}MB以下のファイルを選択してください。`;
    }
    if (file.size > MAX_DRAWING_FILE_BYTES) {
        return `ファイルが大きすぎます。${Math.floor(MAX_DRAWING_FILE_BYTES / 1024 / 1024)}MB以下のファイルを選択してください。`;
    }
    return null;
}

export function dxfEmptyImportMessage(result: {
    warning?: string | { message?: string } | null;
    message?: string | null;
}): string {
    if (typeof result.warning === 'string') return result.warning;
    if (result.warning?.message) return result.warning.message;
    return result.message || DXF_NO_MEMBERS_MESSAGE;
}

/** DXF は平面形状だけ。高さが未入力の部材があることを取込の結果として伝える */
export function dxfHeightMissingMessage(result: {
    diagnostics?: { height_missing?: number | null } | null;
}): string | null {
    const count = Number(result.diagnostics?.height_missing ?? 0);
    if (count <= 0) return null;
    return `高さが未入力の部材 ${count} 件。DXF に高さが無いので、入力するまで数量に入りません。`
        + '部材一覧の下の案内からまとめて入力できます。';
}

export function dxfImportUnitWarning(result: {
    diagnostics?: { unit_warning?: string | null } | null;
}): string | null {
    return result.diagnostics?.unit_warning || null;
}
