import { describe, expect, it } from 'vitest';
import { safeRedirectPath } from './safeRedirect';

describe('safeRedirectPath', () => {
    it.each([
        [null], [undefined], [''], ['projects'],
        ['javascript:alert(1)'], ['JaVaScRiPt:alert(1)'], [' javascript:alert(1)'],
        ['data:text/html,x'], ['https://evil.com'], ['http://evil.com'],
        ['//evil.com'], ['///evil.com'], ['/\\evil.com'], ['\\\\evil.com'],
        ['/\t/evil.com'], ['/\n/evil.com'],
        ['/.//evil.com'], ['/..//evil.com'], ['/foo/..//evil.com'],
        ['/login'], ['/login/'], ['/login?redirect=/x'], ['/login/sub'],
    ])('%j は /projects へ戻す', raw => {
        expect(safeRedirectPath(raw)).toBe('/projects');
    });

    it.each([
        ['/projects'], ['/projects/abc?tab=x#y'], ['/settings/users'], ['/terms'], ['/loginx'],
    ])('%s は自サイトのパスとして通す', raw => {
        expect(safeRedirectPath(raw)).toBe(raw);
    });

    it('正規化した形を返す', () => {
        expect(safeRedirectPath('/a/./b')).toBe('/a/b');
    });

    it('符号化された斜線は同じサイトのパスのまま', () => {
        expect(safeRedirectPath('/%2F%2Fevil.com')).toBe('/%2F%2Fevil.com');
    });

    it('既定の戻り先を変えられる', () => {
        expect(safeRedirectPath('//evil.com', '/')).toBe('/');
    });
});
