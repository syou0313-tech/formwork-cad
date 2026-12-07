import { test, expect, type Page, type Locator, type Request } from '@playwright/test';

/**
 * 表のセル入力の E2E（2026-11-06 B-3）
 *
 * 隔離環境だけで実行する。稼働の画面（3800）と API（8800）には向けない。
 *
 *   PLAYWRIGHT_BASE_URL=http://127.0.0.1:3821 E2E_API_URL=http://127.0.0.1:8821 \
 *   E2E_EMAIL=... E2E_PASSWORD=... E2E_XFF=198.51.100.66 npx playwright test e2e/cell-editing.spec.ts
 *
 * 期待値はすべて手書き。部材の保存は PATCH だけ（単体と一括）。PUT が 1 件でも出たら、
 * 確認画面を見る試験以外で 409 が出たら、どの試験でも失敗にする（afterEach）。
 */
const API = process.env.E2E_API_URL ?? '';
const UI = process.env.PLAYWRIGHT_BASE_URL ?? '';
const EMAIL = process.env.E2E_EMAIL ?? '';
const PASSWORD = process.env.E2E_PASSWORD ?? '';
const XFF = process.env.E2E_XFF ?? '198.51.100.66';

if (/:(3800|8800)\b/.test(API + UI)) {
    throw new Error('稼働環境には向けません');
}

type Json = Record<string, any>;  // eslint-disable-line @typescript-eslint/no-explicit-any
const sleep = (ms: number) => new Promise(r => setTimeout(r, ms));

let cookies: Array<{ name: string; value: string }> | null = null;
const login = async () => {
    if (cookies) return cookies;
    const res = await fetch(`${API}/api/auth/login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Forwarded-For': XFF },
        body: JSON.stringify({ email: EMAIL, password: PASSWORD }),
    });
    expect(res.status).toBe(200);
    cookies = res.headers.getSetCookie().map(c => {
        const pair = c.split(';')[0];
        const i = pair.indexOf('=');
        return { name: pair.slice(0, i), value: pair.slice(i + 1) };
    });
    return cookies;
};
const api = async (method: string, path: string, body?: unknown) => {
    const list = await login();
    const res = await fetch(API + path, {
        method,
        headers: {
            'Content-Type': 'application/json',
            'X-Forwarded-For': XFF,
            Cookie: list.map(c => `${c.name}=${c.value}`).join('; '),
        },
        body: body === undefined ? undefined : JSON.stringify(body),
    });
    let json: Json | null = null;
    try { json = await res.json() as Json; } catch { /* 本文なし */ }
    return { status: res.status, json: json as Json };
};

const mkProject = async (label: string, specs: Json[]) => {
    const project = (await api('POST', '/api/projects', { name: `セル入力 ${label}` })).json;
    const fid = project.floors[0].id as string;
    const byName: Record<string, string> = {};
    for (const spec of specs) {
        const r = await api('POST', `/api/floors/${fid}/members`, spec);
        expect(r.status, JSON.stringify(r.json).slice(0, 200)).toBe(200);
        byName[spec.name as string] = r.json.id as string;
    }
    return { pid: project.id as string, fid, byName };
};
const fetchMembers = async (pid: string): Promise<Json[]> =>
    (await api('GET', `/api/projects/${pid}`)).json.floors[0].members as Json[];
const memberById = async (pid: string, id: string) =>
    (await fetchMembers(pid)).find(m => m.id === id) as Json;

const columns = (i: number, n = 'R'): Json => ({
    type: 'GIR', name: `${n}${String(i).padStart(3, '0')}`, width: 6, depth: 0.3, height: 0.7,
    pos_x: i * 20, pos_y: 0, pos_z: 2.65,
});

/** 名称の次に 幅 → 奥 → 高 → X → Y → Z の順で編集セルが並ぶ */
const COL = { name: 0, width: 1, depth: 2, height: 3, pos_x: 4 } as const;
type ColName = keyof typeof COL;

interface Save {
    memberId: string;
    /** 変えた項目 */
    changes: Json;
    /** 見ていた値 */
    expected: Json;
    batch: boolean;
    url: string;
}
interface Monitor {
    /** 部材ごとの保存（一括は部材ごとに開く） */
    saves: Save[];
    /** 部材の保存の要求の数（一括は 1 回） */
    requests: number;
    batches: number;
    puts: string[];
    others: string[];
    errors: string[];
    responses: number[];
    failures: string[];
    /** 確認画面を見る試験だけ true にする */
    allowConflict: boolean;
}
const monitors: Monitor[] = [];
const watch = (page: Page): Monitor => {
    const m: Monitor = { saves: [], requests: 0, batches: 0, puts: [], others: [], errors: [], responses: [], failures: [], allowConflict: false };
    monitors.push(m);
    page.on('pageerror', e => m.errors.push(e.message.slice(0, 200)));
    page.on('request', (r: Request) => {
        const method = r.method();
        const url = r.url();
        if (!url.includes('/api/') || method === 'GET' || method === 'HEAD' || method === 'OPTIONS') return;
        // 案内のチャットの「使えるか」の確かめ（2026-12-04）は会話が空の POST で、何も保存せず AI も呼ばない。
        // 書込として数えない。会話が 1 件でもあれば書込として数える
        if (method === 'POST' && /\/api\/support\/chat$/.test(url)
            && ((r.postDataJSON() as Json | null)?.messages as unknown[] | undefined)?.length === 0) return;
        const single = /\/api\/members\/([^/?]+)/.exec(url);
        const batch = /\/api\/floors\/[^/]+\/members\/batch/.test(url);
        if (method === 'PUT' && single) {
            m.puts.push(url);
        } else if (method === 'PATCH' && batch) {
            m.requests += 1;
            m.batches += 1;
            for (const item of (r.postDataJSON() as Json).items as Json[]) {
                m.saves.push({ memberId: item.member_id, changes: item.changes, expected: item.expected, batch: true, url });
            }
        } else if (method === 'PATCH' && single) {
            m.requests += 1;
            const body = r.postDataJSON() as Json;
            m.saves.push({ memberId: single[1], changes: body.changes, expected: body.expected, batch: false, url });
        } else {
            m.others.push(`${method} ${url.replace(UI, '')}`);
        }
    });
    page.on('response', r => {
        const method = r.request().method();
        if (method !== 'PATCH' || !/\/api\/members\/|\/members\/batch/.test(r.url())) return;
        m.responses.push(r.status());
        if (r.status() >= 400) {
            void r.text().then(t => m.failures.push(`${r.status()} ${t.slice(0, 160)}`)).catch(() => undefined);
        }
    });
    return m;
};

// どの試験でも: 部材への PUT は 0 件。連続編集で 409 と 422 を出さない
test.afterEach(() => {
    for (const m of monitors.splice(0)) {
        expect(m.puts, '画面から部材への PUT').toEqual([]);
        if (!m.allowConflict) expect(m.responses.filter(st => st === 409), m.failures.join(' / ')).toEqual([]);
    }
});

const open = async (page: Page, pid: string, opts: { wide?: boolean } = {}) => {
    const list = await login();
    await page.context().addCookies(list.map(c => ({
        name: c.name, value: c.value, domain: new URL(UI).hostname, path: '/',
    })));
    await page.goto(`/projects/${pid}`, { waitUntil: 'networkidle', timeout: 60000 });
    await page.waitForSelector('.spreadsheet-body');
    await page.waitForSelector('[data-editable-cell]');
    await sleep(800);
    if (opts.wide) {
        await page.getByRole('button', { name: /表を広げる/ }).click();
        await sleep(400);
    }
};

const rowOf = (page: Page, name: string): Locator => page.locator('[data-ss-row]', { hasText: name });
const cell = (page: Page, name: string, col: ColName): Locator =>
    rowOf(page, name).locator('[data-editable-cell]').nth(COL[col]);
const activeValue = (page: Page) => page.evaluate(() => (document.activeElement as HTMLInputElement | null)?.value);
const activeMode = (page: Page) => page.evaluate(() => document.activeElement?.getAttribute('data-mode'));
const activeTag = (page: Page) => page.evaluate(() => document.activeElement?.tagName);

/** 保存の応答まで待つ（打った数が届いたかは本文と再取得で見る） */
const settled = async (m: Monitor, expected: number, timeoutMs = 15000) => {
    const t0 = Date.now();
    while (m.responses.length < expected && Date.now() - t0 < timeoutMs) await sleep(50);
};
const expectClean = (m: Monitor) => {
    expect(m.errors, 'page error').toEqual([]);
    expect(m.others, '部材の保存以外の書込').toEqual([]);
};

test.skip(!API || !EMAIL, '隔離環境の接続先（E2E_API_URL, E2E_EMAIL）が必要です');

for (const viewport of [{ width: 1366, height: 900 }, { width: 1920, height: 900 }]) {
    test.describe(`セル入力 ${viewport.width}×${viewport.height}`, () => {
        test.use({ viewport, locale: 'ja-JP', extraHTTPHeaders: { 'X-Forwarded-For': XFF } });

        test('クリックして直接打つと、打った値が入力欄・保存要求・再取得で一致する', async ({ page }) => {
            test.setTimeout(240_000);
            const { pid, byName } = await mkProject('直打ち', [columns(0), columns(1), columns(2)]);
            const m = watch(page);
            await open(page, pid);

            for (const delay of [30, 120, 250, 700]) {
                for (const [col, text, expected] of [
                    ['width', '3.5', 3.5], ['width', '12', 12], ['width', '1.2', 1.2], ['width', '0.6', 0.6],
                    ['name', 'G12', 'G12'],
                ] as const) {
                    const before = m.saves.length;
                    await cell(page, 'R001', col).click();
                    await page.keyboard.type(text, { delay });
                    expect(await activeValue(page), `${text} ${delay}ms`).toBe(text);
                    await page.keyboard.press('Enter');
                    await settled(m, before + 1);
                    expect(m.saves.length, `${text} ${delay}ms`).toBe(before + 1);
                    expect(m.saves[before].memberId).toBe(byName.R001);
                    // 変えた項目だけと、その項目について見ていた値だけを送る
                    expect(Object.keys(m.saves[before].changes)).toEqual([col]);
                    expect(m.saves[before].changes[col]).toBe(expected);
                    expect(Object.keys(m.saves[before].expected)).toEqual([col]);
                    expect(m.responses[before], `${text} ${delay}ms ${m.failures.join(' / ')}`).toBe(200);
                    expect((await memberById(pid, byName.R001))[col]).toBe(expected);
                    // 名称を変えたら次の周のために戻す
                    if (col === 'name') {
                        const again = m.saves.length;
                        await cell(page, 'G12', 'name').click();
                        await page.keyboard.type('R001', { delay: 20 });
                        await page.keyboard.press('Enter');
                        await settled(m, again + 1);
                    }
                }
            }
            expectClean(m);
        });

        test('600 は上限で拒否され、保存せず編集を続け、Esc で元の値へ戻る', async ({ page }) => {
            const { pid, byName } = await mkProject('拒否', [columns(0), columns(1)]);
            const m = watch(page);
            await open(page, pid);
            await cell(page, 'R000', 'height').click();
            await page.keyboard.type('600', { delay: 120 });
            await page.keyboard.press('Enter');
            await sleep(500);
            expect(m.saves).toEqual([]);
            expect(await activeValue(page)).toBe('600');
            expect(await activeMode(page)).toBe('edit');
            await expect(page.locator('[data-sonner-toast]').first()).toContainText('上限');
            await page.keyboard.press('Escape');
            expect(await activeValue(page)).toBe('0.7');
            expect((await memberById(pid, byName.R000)).height).toBe(0.7);
            expectClean(m);
        });

        test('6 通りの始め方のどれでも打った値が見ていた部材へ届く', async ({ page }) => {
            test.setTimeout(120_000);
            const { pid, byName } = await mkProject('始め方', [0, 1, 2].map(i => columns(i)));
            const m = watch(page);
            await open(page, pid);

            const starts: Array<[string, string, () => Promise<void>]> = [
                ['クリック', '1.11', async () => { await cell(page, 'R001', 'width').click(); }],
                ['矢印の後', '1.12', async () => {
                    await cell(page, 'R000', 'width').click();
                    await page.keyboard.press('ArrowDown');
                }],
                ['Tab の後', '1.13', async () => {
                    await cell(page, 'R001', 'name').click();
                    await page.keyboard.press('Tab');
                }],
                ['Enter 移動の後', '1.14', async () => {
                    await cell(page, 'R000', 'width').click();
                    await page.keyboard.press('Enter');
                }],
                ['F2', '1.15', async () => {
                    await cell(page, 'R001', 'width').click();
                    await page.keyboard.press('F2');
                }],
                ['ダブルクリック', '1.16', async () => {
                    await cell(page, 'R001', 'width').dblclick();
                }],
            ];
            for (const [label, text, start] of starts) {
                const before = m.saves.length;
                await start();
                await page.keyboard.type(text, { delay: 60 });
                expect(await activeValue(page), label).toBe(text);
                await page.keyboard.press('Enter');
                await settled(m, before + 1);
                expect(m.saves.length, label).toBe(before + 1);
                expect(m.saves[before].memberId, label).toBe(byName.R001);
                expect((await memberById(pid, byName.R001)).width, label).toBe(Number(text));
            }
            expectClean(m);
        });

        test('15 行を Enter で続けて入力し、2.5 秒の再取得と重なっても全部保存される', async ({ page }) => {
            test.setTimeout(180_000);
            const specs = Array.from({ length: 16 }, (_, i) => columns(i));
            const { pid, byName } = await mkProject('連続', specs);
            const m = watch(page);
            await open(page, pid);
            await cell(page, 'R000', 'width').click();
            for (let i = 0; i < 15; i++) {
                const text = (2 + i / 10).toFixed(1);
                await page.keyboard.type(text, { delay: 40 });
                await page.keyboard.press('Enter');
                await sleep(1800);
                expect(await activeTag(page), `${i} 行目の後`).toBe('INPUT');
            }
            await settled(m, 15);
            const members = await fetchMembers(pid);
            for (let i = 0; i < 15; i++) {
                const id = byName[`R${String(i).padStart(3, '0')}`];
                expect(members.find(x => x.id === id)?.width, `${i} 行目`).toBe(Number((2 + i / 10).toFixed(1)));
            }
            // 16 行目は触っていない
            expect(members.find(x => x.id === byName.R015)?.width).toBe(6);
            expect(m.responses.every(s => s === 200), `応答 ${m.responses.join(',')}`).toBe(true);
            expectClean(m);
        });

        test('別の行の確定から 2.4 秒後に打ち始めても、1.2345678 がそのまま保存される', async ({ page }) => {
            const { pid, byName } = await mkProject('2.4 秒', [columns(0), columns(1)]);
            const m = watch(page);
            await open(page, pid);
            await cell(page, 'R000', 'width').click();
            await page.keyboard.type('5.9', { delay: 40 });
            await page.keyboard.press('Enter');
            await settled(m, 1);
            await sleep(2400);
            await cell(page, 'R001', 'depth').click();
            await page.keyboard.type('1.2345678', { delay: 150 });
            expect(await activeValue(page)).toBe('1.2345678');
            await page.keyboard.press('Enter');
            await settled(m, 2);
            expect(m.saves[1].memberId).toBe(byName.R001);
            expect((await memberById(pid, byName.R001)).depth).toBe(1.2345678);
            expectClean(m);
        });

        test('Tab で右へ送って入力し、Shift+Tab で戻る', async ({ page }) => {
            const { pid, byName } = await mkProject('Tab', [columns(0)]);
            const m = watch(page);
            await open(page, pid);
            await cell(page, 'R000', 'width').click();
            await page.keyboard.type('6.5', { delay: 40 });
            await page.keyboard.press('Tab');
            await page.keyboard.type('0.35', { delay: 40 });
            await page.keyboard.press('Tab');
            await page.keyboard.type('0.75', { delay: 40 });
            await page.keyboard.press('Shift+Tab');
            // 応答待ちの間の別の項目は 1 回の送信に重なるので、要求の数でなく保存値を待つ
            await expect.poll(async () => (await memberById(pid, byName.R000)).height, { timeout: 15000 }).toBe(0.75);
            expect(await activeValue(page)).toBe('0.35');
            const saved = await memberById(pid, byName.R000);
            expect([saved.width, saved.depth, saved.height]).toEqual([6.5, 0.35, 0.75]);
            expectClean(m);
        });

        for (const wide of [false, true]) {
            test(`Tab で右端の列（Z）まで進むと入力欄が隠れない（${wide ? '表を広げる' : '通常'}）`, async ({ page }) => {
                const { pid } = await mkProject('右端の列', [columns(0), columns(1)]);
                const m = watch(page);
                await open(page, pid, { wide });
                await cell(page, 'R000', 'name').click();
                await sleep(200);
                // 名称 → 幅 → 奥 → 高 → X → Y → Z
                for (let i = 0; i < 6; i++) {
                    await page.keyboard.press('Tab');
                    await sleep(60);
                }
                const box = await page.evaluate(() => {
                    const input = document.activeElement as HTMLElement;
                    const body = document.querySelector('.spreadsheet-body') as HTMLElement;
                    const r = input.getBoundingClientRect();
                    const b = body.getBoundingClientRect();
                    return { tag: input.tagName, left: r.left, right: r.right, bodyLeft: b.left, bodyRight: b.left + body.clientWidth };
                });
                expect(box.tag).toBe('INPUT');
                expect(box.left).toBeGreaterThanOrEqual(box.bodyLeft);
                expect(box.right).toBeLessThanOrEqual(box.bodyRight);
                // キー移動だけでは保存しない
                expect(m.saves).toEqual([]);
                expectClean(m);
            });
        }

        test('全選択が崩れる操作の後でも、打った値だけが保存される', async ({ page }) => {
            const { pid, byName } = await mkProject('全選択', [columns(0), columns(1), columns(2)]);
            const m = watch(page);
            await open(page, pid);

            // 今の値 0.3 の上で 0 3 と打つのではなく、同じ値 → Esc → 別の値
            await cell(page, 'R000', 'width').click();
            await page.keyboard.type('6', { delay: 30 });
            await page.keyboard.press('Escape');
            await page.keyboard.type('7', { delay: 30 });
            await page.keyboard.press('Enter');
            await settled(m, 1);
            expect((await memberById(pid, byName.R000)).width).toBe(7);

            await cell(page, 'R001', 'depth').click();
            await page.keyboard.press('End');
            await page.keyboard.type('5', { delay: 30 });
            await page.keyboard.press('Enter');
            await settled(m, 2);
            expect((await memberById(pid, byName.R001)).depth).toBe(5);

            await cell(page, 'R002', 'depth').click();
            await page.keyboard.press('Home');
            await page.keyboard.type('5', { delay: 30 });
            await page.keyboard.press('Enter');
            await settled(m, 3);
            expect((await memberById(pid, byName.R002)).depth).toBe(5);
            expectClean(m);
        });

        for (const size of [1, 100]) {
            for (const wide of [false, true]) {
                test(`未選択の行のダブルクリック（${size} 件・${wide ? '表を広げる' : '通常'}）`, async ({ page }) => {
                    test.setTimeout(180_000);
                    const { pid, byName } = await mkProject(`ダブルクリック${size}`, Array.from({ length: size }, (_, i) => columns(i)));
                    const m = watch(page);
                    await open(page, pid, { wide });
                    const bodyBox = (await page.locator('.spreadsheet-body').boundingBox())!;
                    let targetIndex = 0;
                    if (size > 1) {
                        for (let i = 5; i >= 0; i--) {
                            const b = await cell(page, `R00${i}`, 'width').boundingBox();
                            if (b && b.y + b.height / 2 < bodyBox.y + bodyBox.height) { targetIndex = i; break; }
                        }
                    }
                    const name = `R00${targetIndex}`;
                    const target = cell(page, name, 'width');
                    const box = (await target.boundingBox())!;
                    const x = box.x + box.width / 2;
                    const y = box.y + box.height / 2;
                    // セルの中身は div から入力欄に替わるので、ずれは行の位置で見る
                    const targetRow = rowOf(page, name);
                    const rowBefore = (await targetRow.boundingBox())!;

                    await page.mouse.move(x, y);
                    await page.mouse.down();
                    await page.mouse.up();
                    await sleep(80);
                    const dy = (await targetRow.boundingBox())!.y - rowBefore.y;
                    // 1 回のクリックで行が選択される
                    await expect(page.getByText('1 件選択中')).toBeVisible();
                    await expect(targetRow).toHaveClass(/selected/);
                    await page.mouse.down({ clickCount: 2 });
                    await page.mouse.up({ clickCount: 2 });

                    expect(await activeMode(page)).toBe('edit');
                    await page.keyboard.type('0.77', { delay: 80 });
                    expect(await activeValue(page)).toBe('0.77');
                    await page.keyboard.press('Enter');
                    await settled(m, 1);
                    expect(m.saves.length).toBe(1);
                    // 見ていた部材へ届く。これが一番重い
                    expect(m.saves[0].memberId).toBe(byName[name]);
                    expect((await memberById(pid, byName[name])).width).toBe(0.77);
                    expect(dy).toBe(0);
                    expectClean(m);
                });
            }
        }

        // 人が少し遅くダブルクリックすると、OS は単独のクリック 2 回として送る。
        // 間隔によらず表が動かないので、2 回目も同じセルに当たる
        test('表を広げている間、間隔の違う 2 回のクリックのどれでも見ていた部材へ届く', async ({ page }) => {
            test.setTimeout(240_000);
            const { pid, byName } = await mkProject('二度押し', Array.from({ length: 60 }, (_, i) => columns(i)));
            for (const gap of [100, 300, 420, 520, 700, 1000, 2000]) {
                const m = watch(page);
                await open(page, pid, { wide: true });
                const target = cell(page, 'R005', 'depth');
                const row = rowOf(page, 'R005');
                const rowBefore = (await row.boundingBox())!;
                const bodyBefore = (await page.locator('.spreadsheet-body').boundingBox())!;
                const box = (await target.boundingBox())!;
                const value = (0.2 + gap / 10000).toFixed(4);
                await page.mouse.move(box.x + 8, box.y + 8);
                await page.mouse.down();
                await page.mouse.up();
                await sleep(gap);
                await page.mouse.down();
                await page.mouse.up();
                await sleep(30);
                expect((await row.boundingBox())!.y, `間隔 ${gap}ms の行`).toBe(rowBefore.y);
                expect((await page.locator('.spreadsheet-body').boundingBox())!.y, `間隔 ${gap}ms の本体`).toBe(bodyBefore.y);
                await page.keyboard.type(value, { delay: 30 });
                await page.keyboard.press('Enter');
                await settled(m, 1);
                expect(m.saves.map(s => s.memberId), `間隔 ${gap}ms`).toEqual([byName.R005]);
                expect((await memberById(pid, byName.R005)).depth).toBe(Number(value));
                expectClean(m);
                page.removeAllListeners('request');
                page.removeAllListeners('response');
                page.removeAllListeners('pageerror');
            }
        });

        test('表を広げている間、右端のセルを押すと隠れずに見え、2 回目がプロパティ欄へ行かない', async ({ page }) => {
            const { pid, byName } = await mkProject('右端', Array.from({ length: 8 }, (_, i) => columns(i)));
            const m = watch(page);
            await open(page, pid, { wide: true });
            const target = rowOf(page, 'R003').locator('[data-editable-cell]').nth(6);   // Z 列
            const box = (await target.boundingBox())!;
            const x = box.x + box.width - 12;
            const y = box.y + 8;
            await page.mouse.move(x, y);
            await page.mouse.down();
            await page.mouse.up();
            await sleep(700);
            // 押したセルが表の見える範囲に収まっている
            const body = (await page.locator('.spreadsheet-body').evaluate(el => {
                const r = el.getBoundingClientRect();
                return { left: r.left, right: r.left + el.clientWidth };
            }));
            const shown = await page.evaluate(() => (document.activeElement as HTMLElement).closest('[data-ss-cell]')!.getBoundingClientRect().toJSON());
            expect(shown.right).toBeLessThanOrEqual(body.right + 1);
            expect(shown.left).toBeGreaterThanOrEqual(body.left - 1);
            await page.mouse.down();
            await page.mouse.up();
            await sleep(30);
            // 1366 は 2 回目がプロパティ欄の位置に当たるのを最初のセルが受けて編集へ入る。
            // 1920 は重ならないので 2 回目も同じ入力欄に当たり、選択のまま（打てば置き換わる）
            expect(await activeMode(page)).toBe(viewport.width < 1500 ? 'edit' : 'select');
            await page.keyboard.type('3.33', { delay: 30 });
            await page.keyboard.press('Enter');
            await settled(m, 1);
            expect(m.saves.map(s => s.memberId)).toEqual([byName.R003]);
            expect((await memberById(pid, byName.R003)).pos_z).toBe(3.33);
            expectClean(m);
        });

        test('グループの名称を変えて Tab すると、作り直された行の幅へ移り、続けて打った値が同じ行へ届く', async ({ page }) => {
            const project = (await api('POST', '/api/projects', { name: 'セル入力 グループ名称' })).json;
            const pid = project.id as string;
            const fid = project.floors[0].id as string;
            const ids: Record<string, string> = {};
            for (const n of ['A001', 'B001', 'C001']) {
                ids[n] = (await api('POST', `/api/floors/${fid}/members`, { ...columns(0), name: n, pos_x: Object.keys(ids).length * 20 })).json.id as string;
            }
            const m = watch(page);
            await open(page, pid, { wide: true });
            await page.getByLabel('名前でグループ化').check();
            await sleep(200);
            await cell(page, 'B001', 'name').click();
            await page.keyboard.type('BNEW', { delay: 40 });
            await page.keyboard.press('Tab');
            await sleep(80);
            expect(await activeTag(page)).toBe('INPUT');
            expect(await activeMode(page)).toBe('select');
            await settled(m, 1);
            await sleep(100);
            await page.keyboard.type('7.5', { delay: 40 });
            expect(await activeValue(page)).toBe('7.5');
            await page.keyboard.press('Enter');
            await settled(m, 2);
            await sleep(300);
            expect(m.responses).toEqual([200, 200]);
            expect(m.saves.every(s => s.memberId === ids.B001)).toBe(true);
            const members = await fetchMembers(pid);
            const saved = members.find(x => x.id === ids.B001) as Json;
            expect([saved.name, saved.width]).toEqual(['BNEW', 7.5]);
            expect(members.filter(x => x.width === 7.5).length).toBe(1);
            await sleep(300);
            await page.keyboard.press('Escape');
            // Shift+Tab: 左にセルが無いので、作り直された行の名称に留まる
            await cell(page, 'C001', 'name').click();
            await page.keyboard.type('CNEW', { delay: 40 });
            await page.keyboard.press('Shift+Tab');
            await sleep(80);
            expect(await activeTag(page)).toBe('INPUT');
            expect(await activeValue(page)).toBe('CNEW');
            expectClean(m);
        });

        test('絞り込みから外れる名称を Tab で確定すると、隣の部材へ移らず、知らせて、続けて打った値を保存しない', async ({ page }) => {
            const { pid, byName } = await mkProject('絞り込み外れ', [columns(1), columns(2), columns(3)]);
            const m = watch(page);
            await open(page, pid, { wide: true });
            await page.getByLabel('部材名称で検索').fill('R00');
            await sleep(250);
            await cell(page, 'R001', 'name').click();
            await page.keyboard.type('ZZZ', { delay: 30 });
            await page.keyboard.press('Tab');
            await settled(m, 1);
            await sleep(120);
            expect(await activeTag(page)).toBe('DIV');
            await expect(page.locator('[data-sonner-toast]', { hasText: '移動していません' })).toBeVisible();
            await page.keyboard.type('7.5', { delay: 40 });
            await page.keyboard.press('Enter');
            await sleep(600);
            await expect(page.locator('[data-sonner-toast]', { hasText: '打った文字は保存していません' })).toBeVisible();
            expect(m.saves.map(s => s.memberId)).toEqual([byName.R001]);
            const members = await fetchMembers(pid);
            expect(members.filter(x => x.width === 7.5)).toEqual([]);
            expect((members.find(x => x.id === byName.R001) as Json).name).toBe('ZZZ');
            expectClean(m);
        });

        test('編集中にホイールで末尾まで動かしても入力が残り、正しい部材へ保存される', async ({ page }) => {
            test.setTimeout(180_000);
            const { pid, byName } = await mkProject('仮想化', Array.from({ length: 100 }, (_, i) => columns(i)));
            const m = watch(page);
            await open(page, pid, { wide: true });
            await cell(page, 'R002', 'width').click();
            await page.keyboard.type('2.5', { delay: 40 });
            const box = (await page.locator('.spreadsheet-body').boundingBox())!;
            await page.mouse.move(box.x + 200, box.y + 100);
            await page.mouse.wheel(0, 3500);
            await sleep(500);
            await expect(rowOf(page, 'R099')).toBeVisible();
            expect(await activeValue(page)).toBe('2.5');
            expect(await activeMode(page)).toBe('edit');
            await page.keyboard.press('Enter');
            await settled(m, 1);
            expect(m.saves.length).toBe(1);
            expect(m.saves[0].memberId).toBe(byName.R002);
            expect((await memberById(pid, byName.R002)).width).toBe(2.5);
            expectClean(m);
        });

        test('選択した行から矢印で 30 行下へ移って保存しても、選択の行へ戻らない', async ({ page }) => {
            test.setTimeout(180_000);
            const { pid, byName } = await mkProject('戻らない', Array.from({ length: 100 }, (_, i) => columns(i)));
            const m = watch(page);
            await open(page, pid, { wide: true });
            await cell(page, 'R000', 'width').click();
            for (let i = 0; i < 30; i++) await page.keyboard.press('ArrowDown');
            await sleep(200);
            await page.keyboard.type('2.75', { delay: 40 });
            await page.keyboard.press('Enter');
            await settled(m, 1);
            await sleep(3200);
            const scrollTop = await page.locator('.spreadsheet-body').evaluate(el => el.scrollTop);
            expect(scrollTop).toBeGreaterThan(300);
            expect(m.saves[0].memberId).toBe(byName.R030);
            expect((await memberById(pid, byName.R030)).width).toBe(2.75);
            expect(await activeTag(page)).toBe('INPUT');
            expectClean(m);
        });

        test('画面の端を起点に 50 行貼り付けて 50 行入る。編集中の Ctrl+Z は他の部材を戻さない', async ({ page }) => {
            test.setTimeout(240_000);
            const { pid, byName } = await mkProject('貼付', Array.from({ length: 60 }, (_, i) => columns(i)));
            const m = watch(page);
            await open(page, pid, { wide: true });
            // 起点は描かれている行のうち画面の端に近い行。描かれていない行まで入ることを見る
            await cell(page, 'R005', 'width').click();
            await sleep(300);
            await page.locator('.spreadsheet-body').evaluate(el => { el.scrollTop = 0; });
            const text = Array.from({ length: 50 }, (_, i) => (3 + i / 100).toFixed(2)).join('\n');
            await page.evaluate(t => {
                const dt = new DataTransfer();
                dt.setData('text/plain', t);
                document.activeElement!.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }));
            }, text);
            // 50 行が 1 回の一括要求にまとまる
            await settled(m, 1, 60_000);
            expect(m.batches).toBe(1);
            expect(m.requests).toBe(1);
            expect(m.saves.length).toBe(50);
            expect(m.saves.every(save => save.batch && Object.keys(save.changes).join() === 'width' && save.expected.width === 6)).toBe(true);
            expect(m.responses, m.failures.join(' / ')).toEqual([200]);
            const members = await fetchMembers(pid);
            for (let i = 0; i < 50; i++) {
                const id = byName[`R${String(5 + i).padStart(3, '0')}`];
                expect(members.find(x => x.id === id)?.width, `${i} 行目`).toBe(Number((3 + i / 100).toFixed(2)));
            }
            expect(members.find(x => x.id === byName.R004)?.width).toBe(6);
            expect(members.find(x => x.id === byName.R055)?.width).toBe(6);

            // 編集中の Ctrl+Z は入力欄の取り消しだけ。貼り付けた部材へ書かない
            await sleep(500);
            const before = m.saves.length;
            await cell(page, 'R005', 'depth').click();
            await page.keyboard.type('0.4', { delay: 40 });
            await page.keyboard.press('Control+z');
            await sleep(500);
            expect(m.saves.length).toBe(before);
            await page.keyboard.press('Escape');
            expectClean(m);
        });

        test('50 行の貼り付けが Ctrl+Z 1 回で戻り、サーバーにも反映され、もう 1 回で手前の編集が戻る', async ({ page }) => {
            test.setTimeout(180_000);
            const { pid, byName } = await mkProject('貼付の取消', Array.from({ length: 60 }, (_, i) => columns(i)));
            const m = watch(page);
            await open(page, pid, { wide: true });

            // 手前の編集（貼り付けの前の段）
            await cell(page, 'R000', 'height').click();
            await page.keyboard.type('0.95', { delay: 30 });
            await page.keyboard.press('Enter');
            await settled(m, 1);

            await cell(page, 'R005', 'width').click();
            await sleep(200);
            const text = Array.from({ length: 50 }, (_, i) => (3 + i / 100).toFixed(2)).join('\n');
            await page.evaluate(t => {
                const dt = new DataTransfer();
                dt.setData('text/plain', t);
                document.activeElement!.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }));
            }, text);
            await settled(m, 2, 60_000);
            await expect(page.locator('[data-sonner-toast]', { hasText: '50 セルに貼り付けました（取り消しは Ctrl+Z 一回で戻せます）' })).toBeVisible();
            // 再取得の時間を越えても段は増えない
            await sleep(3200);
            expect((await memberById(pid, byName.R020)).width).toBe(3.15);

            // フォーカスは起点のセル（選択中）にある。入力欄の取り消しでなく部材の取り消しになる
            expect(await activeMode(page)).toBe('select');
            const before = m.requests;
            await page.keyboard.press('Control+z');
            await settled(m, before + 1, 60_000);
            await expect(page.locator('[data-sonner-toast]', { hasText: '50 件を元に戻しました' })).toBeVisible();
            expect(m.requests).toBe(before + 1);
            expect(m.batches).toBe(2);
            const undone = await fetchMembers(pid);
            for (let i = 0; i < 50; i++) {
                const id = byName[`R${String(5 + i).padStart(3, '0')}`];
                expect(undone.find(x => x.id === id)?.width, `${i} 行目`).toBe(6);
            }
            // 貼り付けの手前の編集はそのまま
            expect(undone.find(x => x.id === byName.R000)?.height).toBe(0.95);

            // やり直し（Ctrl+Shift+Z）で 50 行が戻る
            const beforeRedo = m.requests;
            await page.keyboard.press('Control+Shift+z');
            await settled(m, beforeRedo + 1, 60_000);
            expect((await memberById(pid, byName.R020)).width).toBe(3.15);
            // 2 回戻すと手前の編集まで戻る
            await page.keyboard.press('Control+z');
            await settled(m, beforeRedo + 2, 60_000);
            await page.keyboard.press('Control+z');
            await settled(m, beforeRedo + 3, 60_000);
            await expect.poll(async () => (await memberById(pid, byName.R000)).height).toBe(0.7);
            expect(m.responses.filter(st => st !== 200), m.failures.join(' / ')).toEqual([]);
            expectClean(m);
        });

        test('＋追加と同じ寸法なしの部材へ、幅→奥→高を Tab で続けて入れて全部 200、輪郭も寸法どおり', async ({ page }) => {
            test.setTimeout(120_000);
            const { pid, byName } = await mkProject('寸法なし', [
                { type: 'COL', name: 'N1', pos_x: 10, pos_y: 5, pos_z: 0 },
                { type: 'COL', name: 'N2', pos_x: 20, pos_y: 5, pos_z: 0 },
            ]);
            const m = watch(page);
            await open(page, pid);
            await expect(cell(page, 'N1', 'width')).toHaveText('未入力');
            await cell(page, 'N1', 'width').click();
            await page.keyboard.type('0.8', { delay: 20 });
            await page.keyboard.press('Tab');
            await page.keyboard.type('0.4', { delay: 20 });
            await page.keyboard.press('Tab');
            await page.keyboard.type('3', { delay: 20 });
            await page.keyboard.press('Enter');
            await expect.poll(async () => (await memberById(pid, byName.N1)).height, { timeout: 15000 }).toBe(3);
            await sleep(300);
            const saved = await memberById(pid, byName.N1);
            expect([saved.width, saved.depth, saved.height]).toEqual([0.8, 0.4, 3]);
            expect(m.responses.every(st => st === 200), `${m.responses.join(',')} ${m.failures.join(' / ')}`).toBe(true);
            // 手計算: 10±0.4, 5±0.2
            const nums = String(saved.geometry).match(/-?\d+(\.\d+)?/g)!.map(Number);
            const xs = nums.filter((_, i) => i % 2 === 0);
            const ys = nums.filter((_, i) => i % 2 === 1);
            expect(Math.min(...xs)).toBeCloseTo(9.6, 9);
            expect(Math.max(...xs)).toBeCloseTo(10.4, 9);
            expect(Math.min(...ys)).toBeCloseTo(4.8, 9);
            expect(Math.max(...ys)).toBeCloseTo(5.2, 9);
            expectClean(m);
        });

        test('2 つの画面: 別の項目はどちらも残り、同じ項目は確認画面で値を並べて選ぶ', async ({ browser }) => {
            test.setTimeout(120_000);
            const { pid, byName } = await mkProject('2 画面', [columns(0), columns(1), columns(2)]);
            const list = await login();
            const mkPage = async () => {
                const ctx = await browser.newContext({ viewport, locale: 'ja-JP', baseURL: UI, extraHTTPHeaders: { 'X-Forwarded-For': XFF } });
                const p = await ctx.newPage();
                await ctx.addCookies(list.map(c => ({ name: c.name, value: c.value, domain: new URL(UI).hostname, path: '/' })));
                await p.goto(`/projects/${pid}`, { waitUntil: 'networkidle', timeout: 60000 });
                await p.waitForSelector('[data-editable-cell]');
                await sleep(500);
                return p;
            };
            const a = await mkPage();
            const b = await mkPage();
            const mb = watch(b);
            mb.allowConflict = true;

            // A が高さ、B が古い画面のまま幅。どちらも残る
            await cell(a, 'R000', 'height').click();
            await a.keyboard.type('0.9', { delay: 20 });
            await a.keyboard.press('Enter');
            await expect.poll(async () => (await memberById(pid, byName.R000)).height).toBe(0.9);
            await cell(b, 'R000', 'width').click();
            await b.keyboard.type('6.5', { delay: 20 });
            await b.keyboard.press('Enter');
            await settled(mb, 1);
            let saved = await memberById(pid, byName.R000);
            expect([saved.width, saved.height]).toEqual([6.5, 0.9]);
            expect(mb.responses).toEqual([200]);
            await sleep(300);

            // 同じ項目。B は 0.3 を見たまま 0.45 を打つ。A は 0.35 を保存済み
            await cell(a, 'R001', 'depth').click();
            await a.keyboard.type('0.35', { delay: 20 });
            await a.keyboard.press('Enter');
            await expect.poll(async () => (await memberById(pid, byName.R001)).depth).toBe(0.35);
            const dialog = b.getByRole('alertdialog');
            await cell(b, 'R001', 'depth').click();
            await b.keyboard.type('0.45', { delay: 20 });
            await b.keyboard.press('Enter');
            await expect(dialog).toBeVisible({ timeout: 15000 });
            // 黙って上書きしない。部材名・項目名は日本語、寸法は m
            expect((await memberById(pid, byName.R001)).depth).toBe(0.35);
            await expect(dialog.locator('[data-conflict-row] td')).toHaveText(['R001', '奥行', '0.3 m', '0.35 m', '0.45 m']);
            // 表は現在の保存値へ戻っている
            await expect(b.locator('[data-save-status]')).toHaveAttribute('data-save-status', 'waiting');

            // 「保存しない」: 他の人の値が残る
            await dialog.getByRole('button', { name: /保存しない/ }).click();
            await expect(dialog).toHaveCount(0);
            expect((await memberById(pid, byName.R001)).depth).toBe(0.35);
            await expect(b.locator('[data-save-status]')).toHaveAttribute('data-save-status', 'saved');

            // もう一度重ねて「上書き」: 見ていた値は現在の保存値で送る
            await cell(a, 'R001', 'depth').click();
            await a.keyboard.type('0.36', { delay: 20 });
            await a.keyboard.press('Enter');
            await expect.poll(async () => (await memberById(pid, byName.R001)).depth).toBe(0.36);
            await cell(b, 'R001', 'depth').click();
            await b.keyboard.type('0.55', { delay: 20 });
            await b.keyboard.press('Enter');
            await expect(dialog).toBeVisible({ timeout: 15000 });
            await dialog.getByRole('button', { name: '自分の入力で上書きして保存' }).click();
            await expect.poll(async () => (await memberById(pid, byName.R001)).depth).toBe(0.55);
            const last = mb.saves[mb.saves.length - 1];
            expect(last.changes).toEqual({ depth: 0.55 });
            expect(last.expected).toEqual({ depth: 0.36 });
            saved = await memberById(pid, byName.R002);
            expect(saved.depth).toBe(0.3);
            expect(mb.errors).toEqual([]);
            await a.context().close();
            await b.context().close();
        });

        test('一括の貼り付けは 1 行でも重なると全部止まり、確認画面で選ぶ', async ({ browser }) => {
            test.setTimeout(120_000);
            const { pid, byName } = await mkProject('一括の競合', [columns(0), columns(1), columns(2)]);
            const list = await login();
            const ctx = await browser.newContext({ viewport, locale: 'ja-JP', baseURL: UI, extraHTTPHeaders: { 'X-Forwarded-For': XFF } });
            const page = await ctx.newPage();
            await ctx.addCookies(list.map(c => ({ name: c.name, value: c.value, domain: new URL(UI).hostname, path: '/' })));
            const m = watch(page);
            m.allowConflict = true;
            await page.goto(`/projects/${pid}`, { waitUntil: 'networkidle', timeout: 60000 });
            await page.waitForSelector('[data-editable-cell]');
            await sleep(500);
            // 画面を開いた後に他の人が R001 の幅を変える
            const other = await api('PATCH', `/api/members/${byName.R001}`, { changes: { width: 6.2 }, expected: { width: 6 } });
            expect(other.status).toBe(200);
            await cell(page, 'R000', 'width').click();
            await sleep(100);
            await page.evaluate(t => {
                const dt = new DataTransfer();
                dt.setData('text/plain', t);
                document.activeElement!.dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }));
            }, '7.1\n7.2\n7.3');
            const dialog = page.getByRole('alertdialog');
            await expect(dialog).toBeVisible({ timeout: 15000 });
            expect(m.responses).toEqual([409]);
            await expect(dialog.locator('[data-conflict-row] td')).toHaveText(['R001', '幅', '6 m', '6.2 m', '7.2 m']);
            await expect(dialog).toContainText('3 件の部材のどれも保存していません');
            // 全部止まっている
            let ms = await fetchMembers(pid);
            expect([byName.R000, byName.R001, byName.R002].map(id => ms.find(x => x.id === id)?.width)).toEqual([6, 6.2, 6]);
            await expect(page.locator('[data-sonner-toast]', { hasText: '貼り付けました' })).toHaveCount(0);

            // 「残りを保存」: 重なった項目は保存値を残す
            await dialog.getByRole('button', { name: /残りを保存/ }).click();
            await expect.poll(async () => (await memberById(pid, byName.R002)).width).toBe(7.3);
            ms = await fetchMembers(pid);
            expect([byName.R000, byName.R001, byName.R002].map(id => ms.find(x => x.id === id)?.width)).toEqual([7.1, 6.2, 7.3]);
            expect(m.errors).toEqual([]);
            await ctx.close();
        });

        test('プロパティ欄の階段: 応答が遅くても打った値がそのまま残り、確定で 1 回だけ保存する。空欄は未入力', async ({ page }) => {
            test.setTimeout(120_000);
            const { pid, byName } = await mkProject('階段', [
                { type: 'STR', name: 'ST1', width: 1.2, depth: 3, height: 3, pos_x: 0, pos_y: 0, pos_z: 1.5, properties: { riser: 180, tread: 260, step_count: 16 } },
            ]);
            const m = watch(page);
            // 応答を 300ms 遅らせる（打鍵ごとの保存なら入力が崩れる条件）
            await page.route(`**/api/members/${byName.ST1}`, async route => {
                if (route.request().method() === 'PATCH') await sleep(300);
                await route.continue();
            });
            await open(page, pid);
            await cell(page, 'ST1', 'width').click();
            await sleep(400);
            const panel = page.getByRole('complementary');
            const riser = panel.getByLabel('蹴上');
            await riser.click();
            await riser.fill('');
            await page.keyboard.type('195.5', { delay: 60 });
            expect(await riser.inputValue()).toBe('195.5');
            expect(m.saves).toEqual([]);
            const tread = panel.getByLabel('踏面');
            await tread.click();
            await expect.poll(() => m.saves.length).toBe(1);
            expect(m.saves[0].changes).toEqual({ properties: { riser: 195.5 } });
            expect(m.saves[0].expected).toEqual({ properties: { riser: 180 } });
            await tread.fill('');
            await page.keyboard.type('275', { delay: 60 });
            await page.keyboard.press('Enter');
            expect(await tread.inputValue()).toBe('275');
            // 段数を空にすると 0 でなくキーの削除
            const steps = panel.getByLabel('段数');
            await steps.fill('');
            await steps.blur();
            await expect.poll(async () => (await memberById(pid, byName.ST1)).properties?.step_count, { timeout: 10000 }).toBeUndefined();
            await sleep(500);
            const saved = await memberById(pid, byName.ST1);
            expect(saved.properties.riser).toBe(195.5);
            expect(saved.properties.tread).toBe(275);
            // 応答待ちの間の編集は次の要求にまとまるので、要求の数は 2 か 3（値は上で確かめた）
            expect(m.saves.length).toBeGreaterThanOrEqual(2);
            expect(m.saves.length).toBeLessThanOrEqual(3);
            expect(m.responses.every(st => st === 200), m.failures.join(' / ')).toBe(true);
            expectClean(m);
        });

        test('ゴミ箱へ移して Ctrl+Z で戻り、再読込しても戻っている。入力欄の Ctrl+Z は入力欄のまま', async ({ page }) => {
            test.setTimeout(120_000);
            const { pid, byName } = await mkProject('ゴミ箱', [columns(0), columns(1)]);
            const m = watch(page);
            await open(page, pid);
            await cell(page, 'R000', 'width').click();
            await sleep(300);
            await page.getByTitle('ゴミ箱へ移動').click();
            await expect.poll(async () => (await memberById(pid, byName.R000)).is_deleted).toBe(true);
            expect(m.saves[0].changes).toEqual({ is_deleted: true });
            // ボタンにフォーカスがある状態の Ctrl+Z
            await page.keyboard.press('Control+z');
            await expect.poll(async () => (await memberById(pid, byName.R000)).is_deleted).toBe(false);
            await expect(page.locator('[data-sonner-toast]', { hasText: '元に戻しました' })).toBeVisible();
            await page.reload({ waitUntil: 'networkidle' });
            await page.waitForSelector('[data-editable-cell]');
            expect((await memberById(pid, byName.R000)).is_deleted).toBe(false);

            // プロパティ欄で打っている間の Ctrl+Z は入力欄のもの。部材へ書かない
            await cell(page, 'R001', 'width').click();
            await sleep(300);
            const before = m.requests;
            const name = page.getByRole('complementary').getByLabel('符号');
            await name.fill('');
            await page.keyboard.type('X', { delay: 20 });
            await page.keyboard.press('Control+z');
            await sleep(400);
            expect(m.requests).toBe(before);
            await page.keyboard.press('Escape');
            expectClean(m);
        });

        test('一覧からの削除は確認文に取り消せないと書き、削除の後の Ctrl+Z は他の部材を戻さない', async ({ page }) => {
            test.setTimeout(120_000);
            const { pid, byName } = await mkProject('削除', [columns(0), columns(1), columns(2)]);
            const m = watch(page);
            await open(page, pid);
            // 消す部材を編集してから消す（履歴に残っていると取り消しが必ず失敗する）
            await cell(page, 'R000', 'depth').click();
            await page.keyboard.type('0.41', { delay: 20 });
            await page.keyboard.press('Enter');
            await settled(m, 1);
            await rowOf(page, 'R000').locator('[data-editable-cell]').first().click();
            await sleep(200);
            const messages: string[] = [];
            page.on('dialog', async d => { messages.push(d.message()); await d.accept(); });
            await page.getByRole('button', { name: '選択中の1件を削除' }).click();
            await expect(page.locator('[data-sonner-toast]', { hasText: '1 件中 1 件を削除しました' })).toBeVisible();
            expect(messages.join()).toContain('この操作は取り消せません');
            await expect(rowOf(page, 'R000')).toHaveCount(0);
            const ms = await fetchMembers(pid);
            expect(ms.find(x => x.id === byName.R000)).toBeUndefined();
            // 消した部材の段は履歴から外れているので、戻す先がない
            const before = m.requests;
            await page.locator('body').click({ position: { x: 2, y: 2 } });
            await page.keyboard.press('Control+z');
            await expect(page.locator('[data-sonner-toast]', { hasText: '戻せる変更がありません' })).toBeVisible();
            expect(m.requests).toBe(before);
            // others の DELETE は想定どおりの操作
            expect(m.others.filter(o => !o.startsWith('DELETE'))).toEqual([]);
            expect(m.errors).toEqual([]);
        });

        test('未送信の間は保存中と出し、タブを閉じる時に警告する。失敗中は緑のままにしない', async ({ page }) => {
            test.setTimeout(90_000);
            const { pid, byName } = await mkProject('保存の状態', [columns(0), columns(1)]);
            const m = watch(page);
            let release: () => void = () => undefined;
            await page.route(`**/api/members/${byName.R000}`, async route => {
                if (route.request().method() === 'PATCH') await new Promise<void>(done => { release = done; });
                await route.continue();
            });
            await open(page, pid);
            const status = page.locator('[data-save-status]');
            await expect(status).toHaveAttribute('data-save-status', 'saved');
            await cell(page, 'R000', 'width').click();
            await page.keyboard.type('6.6', { delay: 20 });
            await page.keyboard.press('Enter');
            await expect(status).toHaveAttribute('data-save-status', 'pending');
            const prevented = await page.evaluate(() => {
                const e = new Event('beforeunload', { cancelable: true });
                window.dispatchEvent(e);
                return e.defaultPrevented;
            });
            expect(prevented).toBe(true);
            release();
            await expect(status).toHaveAttribute('data-save-status', 'saved');
            const after = await page.evaluate(() => {
                const e = new Event('beforeunload', { cancelable: true });
                window.dispatchEvent(e);
                return e.defaultPrevented;
            });
            expect(after).toBe(false);
            await page.unroute(`**/api/members/${byName.R000}`);

            // サーバーの拒否（梁せいの上限 5m）: 緑のままにせず、次の成功で戻る
            await cell(page, 'R001', 'height').click();
            await page.keyboard.type('19', { delay: 20 });
            await page.keyboard.press('Enter');
            await expect(status).toHaveAttribute('data-save-status', 'failed', { timeout: 15000 });
            await expect(status).toContainText('保存できませんでした');
            expect((await memberById(pid, byName.R001)).height).toBe(0.7);
            await cell(page, 'R001', 'height').click();
            await page.keyboard.type('0.75', { delay: 20 });
            await page.keyboard.press('Enter');
            await expect(status).toHaveAttribute('data-save-status', 'saved', { timeout: 15000 });
            expectClean(m);
        });

        test('日本語入力の模擬: 変換中の Enter で保存せず、確定後の Enter で下へ移る', async ({ page }) => {
            const { pid, byName } = await mkProject('変換', [columns(0), columns(1)]);
            const m = watch(page);
            await open(page, pid);
            await cell(page, 'R000', 'name').click();
            const cdp = await page.context().newCDPSession(page);
            await cdp.send('Input.dispatchKeyEvent', { type: 'rawKeyDown', windowsVirtualKeyCode: 229, key: 'Process', code: 'KeyK' });
            await cdp.send('Input.imeSetComposition', { text: 'かしら', selectionStart: 3, selectionEnd: 3 });
            expect(await activeValue(page)).toBe('かしら');
            expect(await activeMode(page)).toBe('edit');
            // 変換確定の Enter（isComposing の keydown）
            await cdp.send('Input.dispatchKeyEvent', { type: 'rawKeyDown', windowsVirtualKeyCode: 229, key: 'Process', code: 'Enter' });
            await sleep(200);
            expect(m.saves).toEqual([]);
            await cdp.send('Input.insertText', { text: '頭' });
            expect(await activeValue(page)).toBe('頭');
            expect(m.saves).toEqual([]);
            await page.keyboard.press('Enter');
            await settled(m, 1);
            expect(m.saves.length).toBe(1);
            expect(m.saves[0].memberId).toBe(byName.R000);
            expect(m.saves[0].changes).toEqual({ name: '頭' });
            expect(m.saves[0].expected).toEqual({ name: 'R000' });
            expect(await activeValue(page)).toBe('R001');
            expectClean(m);
        });

        test('全角で打った 3.5 は 3.5 として保存される（日本語入力のままの数字）', async ({ page }) => {
            const { pid, byName } = await mkProject('全角', [columns(0), columns(1)]);
            const m = watch(page);
            await open(page, pid);
            await cell(page, 'R000', 'width').click();
            const cdp = await page.context().newCDPSession(page);
            await cdp.send('Input.imeSetComposition', { text: '３。５', selectionStart: 3, selectionEnd: 3 });
            await cdp.send('Input.insertText', { text: '３。５' });
            await page.keyboard.press('Enter');
            await settled(m, 1);
            expect(m.saves[0].memberId).toBe(byName.R000);
            expect((await memberById(pid, byName.R000)).width).toBe(3.5);
            expectClean(m);
        });

        test('名称の確定で行が入れ替わっても、移動先の入力欄からフォーカスが外れない', async ({ page }) => {
            const { pid, byName } = await mkProject('入替', [columns(0), columns(1)]);
            const m = watch(page);
            await open(page, pid);
            await cell(page, 'R001', 'name').click();
            await page.keyboard.type('A', { delay: 40 });
            await page.keyboard.press('Shift+Enter');
            await settled(m, 1);
            await sleep(300);
            expect(m.saves[0].memberId).toBe(byName.R001);
            expect(await activeValue(page)).toBe('R000');
            expect(await activeMode(page)).toBe('select');
            expectClean(m);
        });

        test('寸法が null の部材は 0 と出さず「未入力」を出し、空のまま確定しても保存しない', async ({ page }) => {
            const { pid, fid } = await mkProject('未入力', [columns(0), columns(1)]);
            // 今の API では null を保存できないので、画面が受け取る応答だけを null にする
            await page.route(new RegExp(`/api/floors/${fid}/members/?(\\?.*)?$`), async route => {
                if (route.request().method() !== 'GET') return route.continue();
                const res = await route.fetch();
                const json = await res.json() as Json;
                for (const member of json.members as Json[]) {
                    if (member.name === 'R000') member.width = null;
                }
                await route.fulfill({ response: res, json });
            });
            const m = watch(page);
            await open(page, pid);
            await expect(cell(page, 'R000', 'width')).toHaveText('未入力');
            await cell(page, 'R000', 'width').click();
            expect(await activeValue(page)).toBe('');
            await page.keyboard.press('F2');
            await page.keyboard.press('Enter');
            await sleep(400);
            expect(m.saves).toEqual([]);
            expectClean(m);
        });

        test('並べ替え・絞り込み・グループ表示の後でも見ていた部材へ届く', async ({ page }) => {
            test.setTimeout(120_000);
            const specs = [
                { ...columns(0), name: 'S1', width: 1 }, { ...columns(1), name: 'S2', width: 2 },
                { ...columns(2), name: 'S3', width: 3 }, { ...columns(3), name: 'S3', width: 3 },
            ];
            const project = (await api('POST', '/api/projects', { name: 'セル入力 並べ替え' })).json;
            const pid = project.id as string;
            const fid = project.floors[0].id as string;
            const ids: string[] = [];
            for (const s of specs) ids.push((await api('POST', `/api/floors/${fid}/members`, s)).json.id as string);
            const m = watch(page);
            await open(page, pid, { wide: true });

            // 名称の降順（S3, S3, S2, S1）
            await page.locator('.spreadsheet-th', { hasText: '名称' }).click();
            await sleep(200);
            await cell(page, 'S2', 'width').click();
            await page.keyboard.type('2.25', { delay: 40 });
            await page.keyboard.press('Enter');
            await settled(m, 1);
            expect(m.saves[0].memberId).toBe(ids[1]);
            expect((await memberById(pid, ids[1])).width).toBe(2.25);

            // 絞り込み
            await page.getByLabel('部材名称で検索').fill('S1');
            await sleep(200);
            await cell(page, 'S1', 'width').click();
            await page.keyboard.type('1.25', { delay: 40 });
            await page.keyboard.press('Enter');
            await settled(m, 2);
            expect(m.saves[1].memberId).toBe(ids[0]);
            expect((await memberById(pid, ids[0])).width).toBe(1.25);
            await page.getByLabel('部材名称で検索').fill('');
            await sleep(200);

            // グループ表示の代表行は同名の 2 件へ 1 回の要求で届き、他へは届かない
            await page.getByLabel('名前でグループ化').check();
            await sleep(200);
            await cell(page, 'S3', 'width').click();
            await page.keyboard.type('3.25', { delay: 40 });
            await page.keyboard.press('Enter');
            await settled(m, 3);
            expect(m.batches).toBe(1);
            expect(m.responses, m.failures.join(' / ')).toEqual([200, 200, 200]);
            expect(m.saves.slice(2).map(s => s.memberId).sort()).toEqual([ids[2], ids[3]].sort());
            expect(m.saves.slice(2).every(s => s.changes.width === 3.25 && s.expected.width === 3)).toBe(true);
            await sleep(500);
            const members = await fetchMembers(pid);
            expect(members.find(x => x.id === ids[2])?.width).toBe(3.25);
            expect(members.find(x => x.id === ids[3])?.width).toBe(3.25);
            expect(members.find(x => x.id === ids[0])?.width).toBe(1.25);
            expect(members.find(x => x.id === ids[1])?.width).toBe(2.25);
            expectClean(m);
        });
    });
}

/**
 * 値の正確さ。面積の期待値は製品のコードを読まずに書く:
 *   docs/verification/2026-10-06-product-refinement/rule-coverage.md 「柱=周長×高さ」
 *   幅 0.8・奥 0.8・高 3.5 → 周長 3.2 × 3.5 = 11.20㎡。体積 0.8×0.8×3.5 = 2.240m³
 *   高 4.0 に変更 → 周長 3.2 × 4.0 = 12.80㎡
 */
test.describe('孤立した柱の正確さと面積の表示', () => {
    for (const viewport of [{ width: 1366, height: 900 }, { width: 1920, height: 900 }]) {
        test.use({ locale: 'ja-JP', extraHTTPHeaders: { 'X-Forwarded-For': XFF } });

        test(`${viewport.width}: セルから打った寸法が完全一致し、積算の結果が手計算と合う`, async ({ page }) => {
            test.setTimeout(240_000);
            await page.setViewportSize(viewport);
            const project = (await api('POST', '/api/projects', { name: 'セル入力 孤立柱' })).json;
            const pid = project.id as string;
            const fid = project.floors[0].id as string;
            await api('PUT', `/api/projects/${pid}`, { settings: { edge_face_policy: 'exclude' } });
            // 1m 角から打ち直す（寸法なしの部材へ入れる経路は別の試験で見る）
            const created = await api('POST', `/api/floors/${fid}/members`, {
                type: 'COL', name: 'K1', width: 1, depth: 1, height: 1, pos_x: 0, pos_y: 0, pos_z: 1.75,
            });
            expect(created.status, JSON.stringify(created.json).slice(0, 200)).toBe(200);
            const id = created.json.id as string;
            const m = watch(page);
            await open(page, pid);

            // 積算の前の新しい部材は、面積を 0 と出さず未計算と出す
            await expect(page.locator('[data-area-tone]').first()).toHaveText('未計算');

            // 幅・奥・高を打つ
            await cell(page, 'K1', 'width').click();
            await page.keyboard.type('0.8', { delay: 60 });
            await page.keyboard.press('Tab');
            await page.keyboard.type('0.8', { delay: 60 });
            await page.keyboard.press('Tab');
            await page.keyboard.type('3.5', { delay: 60 });
            await page.keyboard.press('Enter');
            await expect.poll(async () => (await memberById(pid, id)).height, { timeout: 15000 }).toBe(3.5);
            await sleep(500);
            const saved = await memberById(pid, id);
            expect([saved.width, saved.depth, saved.height]).toEqual([0.8, 0.8, 3.5]);

            // 積算（API で実行し、画面を読み直す）
            const recalc = async () => {
                const accepted = await api('POST', `/api/projects/${pid}/calculation/recalc`);
                expect(accepted.status).toBe(202);
                const t0 = Date.now();
                for (;;) {
                    const task = await api('GET', `/api/spatial-calc/tasks/${accepted.json.task_id as string}`);
                    if (task.json.status === 'COMPLETED') return;
                    expect(task.json.status).not.toBe('FAILED');
                    expect(Date.now() - t0).toBeLessThan(120_000);
                    await sleep(1000);
                }
            };
            await recalc();
            // 製品の積算結果を部材の明細で照合する（完全一致）
            const report = (await api('GET', `/api/projects/${pid}/calculation`)).json;
            const row = (report.details as Json[]).find(d => d.name === 'K1') as Json;
            expect(row.calculation_status).toBe('calculated');
            expect(row.formwork_area).toBe(11.2);
            expect(row.concrete_volume).toBe(2.24);

            await page.reload({ waitUntil: 'networkidle' });
            await page.waitForSelector('[data-area-tone]');
            const areaCell = page.locator('[data-area-tone]').first();
            await expect(areaCell).toHaveText('11.20');
            await expect(areaCell).toHaveAttribute('data-area-tone', 'normal');
            await expect(page.locator('span[title]').getByText('要再計算', { exact: true })).toHaveCount(0);

            // 寸法を変えると、積算まで面積は変更前の値として薄く出て、見出しに「要再計算」が付く（2026-11-15 から）
            await cell(page, 'K1', 'height').click();
            await page.keyboard.type('4', { delay: 60 });
            await page.keyboard.press('Enter');
            await expect(areaCell).toHaveAttribute('data-area-tone', 'stale', { timeout: 15000 });
            await expect(areaCell).toHaveText('11.20');
            // 文言は製品の用語（TERMS.staleDescription・2026-11-15 に途中失敗の説明へ揃えた）
            await expect(areaCell).toHaveAttribute('title', /^現在の入力・設定での計算が完了していません。/);
            await expect(page.locator('span[title]').getByText('要再計算', { exact: true })).toHaveCount(1);
            // 2.5 秒の再取得の後も裏で数字が変わらない
            await sleep(3500);
            await expect(areaCell).toHaveText('11.20');

            await recalc();
            const report2 = (await api('GET', `/api/projects/${pid}/calculation`)).json;
            expect((report2.details as Json[]).find(d => d.name === 'K1')?.formwork_area).toBe(12.8);
            await page.reload({ waitUntil: 'networkidle' });
            await page.waitForSelector('[data-area-tone]');
            await expect(areaCell).toHaveText('12.80');
            await expect(areaCell).toHaveAttribute('data-area-tone', 'normal');
            expect(m.errors).toEqual([]);
        });
    }
});
