import { describe, expect, it } from 'vitest';
import { assignableRoles } from './roles';

describe('assignableRoles', () => {
    it.each([
        ['owner', ['owner', 'admin', 'member', 'viewer']],
        ['OWNER', ['owner', 'admin', 'member', 'viewer']],
        ['admin', ['admin', 'member', 'viewer']],
        ['member', []],
        ['viewer', []],
        [undefined, []],
        [null, []],
        ['superuser', []],
    ])('%s', (role, expected) => {
        expect(assignableRoles(role)).toEqual(expected);
    });
});
