import { describe, expect, it } from 'vitest';
import {
    AI_DRAWING_FILE_ACCEPT,
    DRAWING_FILE_ACCEPT,
    DXF_FILE_ACCEPT,
    MAX_DRAWING_FILE_BYTES,
    MAX_JWW_FILE_BYTES,
    dxfEmptyImportMessage,
    dxfImportUnitWarning,
    drawingFileKind,
    drawingFileValidationError,
} from './drawing-file-formats';

const file = (name: string, size = 100) => ({ name, size } as File);

describe('drawing-file-formats', () => {
    it.each([
        'plan.pdf', 'plan.PNG', 'plan.jpg', 'plan.JPEG', 'plan.jfif',
        'plan.webp', 'plan.BMP', 'plan.tif', 'plan.TIFF', 'plan.jww', 'plan.JWW',
    ])('%s をAI読取形式として判定する', (name) => {
        expect(drawingFileKind(name)).toBe('ai');
        expect(drawingFileValidationError(file(name))).toBeNull();
    });

    it('DXFをCAD直接取込として判定する', () => {
        expect(drawingFileKind('躯体図.DXF')).toBe('dxf');
        expect(drawingFileValidationError(file('躯体図.DXF'))).toBeNull();
    });

    it('accept属性に全対応拡張子を列挙する', () => {
        for (const extension of ['.pdf', '.png', '.jpg', '.jpeg', '.jfif', '.webp', '.bmp', '.tif', '.tiff', '.jww']) {
            expect(AI_DRAWING_FILE_ACCEPT.split(',')).toContain(extension);
            expect(DRAWING_FILE_ACCEPT.split(',')).toContain(extension);
        }
        expect(DRAWING_FILE_ACCEPT.split(',')).toContain('.dxf');
        expect(DXF_FILE_ACCEPT).toBe('.dxf');
        expect(AI_DRAWING_FILE_ACCEPT.split(',')).not.toContain('.dxf');
    });

    it.each(['drawing.dwg'])(
        '%s はDXF/PDFへの変換方法を案内する',
        (name) => {
            const message = drawingFileValidationError(file(name));
            expect(message).toContain('直接取り込めません');
            expect(message).toContain('DXF');
            expect(message).toContain('PDF');
        },
    );

    it('JWWは変換案内を出さずAI読取へ送る', () => {
        expect(drawingFileKind('基礎伏図.JWW')).toBe('ai');
        expect(drawingFileValidationError(file('基礎伏図.JWW'))).toBeNull();
    });

    it('AI専用欄ではDXFを拒否する', () => {
        expect(drawingFileValidationError(file('schedule.dxf'), { allowDxf: false }))
            .toContain('対応していません');
    });

    it('空ファイルと100MB超を拒否する', () => {
        expect(drawingFileValidationError(file('empty.pdf', 0))).toContain('空のファイル');
        expect(drawingFileValidationError(file('huge.pdf', MAX_DRAWING_FILE_BYTES + 1)))
            .toContain('100MB以下');
    });

    it('JWWは展開要素数の増大に備えて64MBで止める', () => {
        expect(drawingFileValidationError(file('huge.jww', MAX_JWW_FILE_BYTES + 1)))
            .toContain('64MB以下');
    });

    it('未知の拡張子を対応形式つきで拒否する', () => {
        const message = drawingFileValidationError(file('drawing.svg'));
        expect(message).toContain('対応していません');
        expect(message).toContain('TIFF/TIF');
        expect(message).toContain('DXF');
    });

    it('DXFの0件応答から、文字列・警告オブジェクト・既定案内を安全に取り出す', () => {
        expect(dxfEmptyImportMessage({ warning: '文字列警告' })).toBe('文字列警告');
        expect(dxfEmptyImportMessage({ warning: { message: '構造化警告' } })).toBe('構造化警告');
        expect(dxfEmptyImportMessage({})).toContain('閉じた部材形状');
    });

    it('DXF単位未設定の警告を診断情報から取り出す', () => {
        expect(dxfImportUnitWarning({
            diagnostics: { unit_warning: '単位未設定のためmmとして読み込みました' },
        })).toContain('mm');
        expect(dxfImportUnitWarning({})).toBeNull();
    });
});
