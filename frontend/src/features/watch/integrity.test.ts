import { describe, expect, it } from 'vitest';
import { integrityMessage } from './integrity';

const item = (title: string, resolved = false) => ({
    key: title, kind: 'connectivity', title, evidence: '', state: 'unanswered', resolved, handling: 'ask', question: '',
});

describe('整合性検証のボタンの文（決定 15 の ④）', () => {
    it('旧版の応答（validated だけ）は「正常」と言わない', () => {
        const res = integrityMessage({ validated: 3 } as never);
        expect(res.level).toBe('error');
        expect(res.message).not.toContain('正常');
    });

    it('片付いていない疑いがあれば警告し、見張りの画面へ案内する', () => {
        const res = integrityMessage({
            items: [item('両端が柱・壁・梁に乗っていない梁 1 本'), item('片持ち', true)],
            open: 1, total: 2, checks: [], not_checked: [], cleared_old_marks: 0,
        });
        expect(res.level).toBe('warning');
        expect(res.message).toContain('1 件');
        expect(res.message).toContain('両端が柱・壁・梁に乗っていない梁 1 本');
        expect(res.message).not.toContain('片持ち');
        expect(res.showWatch).toBe(true);
    });

    it('見張りを流せなかった時は、疑いが 0 でも正常と言わない', () => {
        const res = integrityMessage({
            items: [], open: 0, total: 0, checks: [], cleared_old_marks: 0,
            not_checked: [{ watch: 'connectivity', label: 'つながり', error: 'RuntimeError', skipped_by: null }],
        });
        expect(res.level).toBe('error');
        expect(res.message).toContain('つながり');
        expect(res.message).toContain('分かりません');
    });

    it('疑いが無く、全部流せた時だけ正常と出す', () => {
        const res = integrityMessage({ items: [], open: 0, total: 0, checks: [], not_checked: [], cleared_old_marks: 0 });
        expect(res.level).toBe('success');
        expect(res.showWatch).toBe(false);
    });
});
