import { describe, it, expect } from 'vitest';

// Integration tests create and mutate data in a running backend. They must be
// explicitly enabled so the default unit-test command remains hermetic.
const RUN_INTEGRATION = process.env.FORMWORK_RUN_INTEGRATION === '1';
const API_BASE_URL = process.env.FORMWORK_TEST_API_BASE_URL ?? '';
const EMAIL = process.env.FORMWORK_TEST_EMAIL ?? '';
const PASSWORD = process.env.FORMWORK_TEST_PASSWORD ?? '';

if (RUN_INTEGRATION && (!API_BASE_URL || !EMAIL || !PASSWORD)) {
    throw new Error(
        'Specify the isolated FORMWORK_TEST_API_BASE_URL, FORMWORK_TEST_EMAIL and FORMWORK_TEST_PASSWORD'
    );
}
if (RUN_INTEGRATION) {
    const target = new URL(API_BASE_URL);
    if (['localhost', '127.0.0.1', '[::1]'].includes(target.hostname) && ['3800', '3840', '8800'].includes(target.port)) {
        throw new Error('数量の統合試験には専用のデータベースを持つ隔離環境を指定してください');
    }
}

const integrationDescribe = RUN_INTEGRATION ? describe : describe.skip;

integrationDescribe('Spatial Calculation API Integration', () => {
    let cookie = '';
    let projectId = '';
    let orgId = '';

    // Helper to fetch with cookies
    const fetchWithCookie = async (url: string, options: RequestInit = {}) => {
        const headers = {
            'Content-Type': 'application/json',
            ...(options.headers || {}),
            ...(cookie ? { 'Cookie': cookie } : {}),
        };
        const fullUrl = `${API_BASE_URL}${url}`;
        try {
            return await fetch(fullUrl, { ...options, headers });
        } catch (e) {
            console.error(`Fetch failed for ${fullUrl}:`, e);
            throw e;
        }
    };

    it('should connect to root endpoint', async () => {
        const response = await fetch(`${API_BASE_URL.replace('/api', '')}/`);
        if (response.status !== 200) {
            console.error('Root Connection Failed:', response.status);
            console.error('Root Body:', await response.text());
        }
        expect(response.status).toBe(200);
    });

    it('should login and get cookie', async () => {
        const response = await fetch(`${API_BASE_URL}/auth/login`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                email: EMAIL,
                password: PASSWORD
            }),
        });

        if (response.status !== 200) {
            console.error('Login Failed Status:', response.status);
            console.error('Login Failed Body:', await response.text());
        }
        expect(response.status).toBe(200);

        // Extract set-cookie header
        const setCookie = response.headers.get('set-cookie');
        expect(setCookie).toBeTruthy();
        if (setCookie) {
            cookie = setCookie.split(';')[0]; // Simple extraction
        }
    });

    it('should get current organization', async () => {
        const response = await fetchWithCookie('/organizations/current');
        expect(response.status).toBe(200);
        const data = await response.json();
        expect(data.id).toBeTruthy();
        orgId = data.id;
    });

    it('should create a test project', async () => {
        expect(orgId).toBeTruthy();
        const pResponse = await fetchWithCookie('/projects/', {
            method: 'POST',
            body: JSON.stringify({
                name: 'Integration Test Project',
                description: 'Created by Vitest'
            })
        });
        if (pResponse.status !== 200) {
            console.error('Create Project Failed:', pResponse.status);
            console.error('Body:', await pResponse.text());
        }
        expect(pResponse.status).toBe(200);
        const project = await pResponse.json();
        projectId = project.id;
        expect(projectId).toBeTruthy();
    });

    it('should start spatial calculation job (even if empty)', async () => {
        expect(projectId).toBeTruthy();
        const response = await fetchWithCookie(`/spatial-calc/calculate/quantities?project_id=${projectId}`, {
            method: 'POST',
        });
        expect(response.status).toBe(202);
        const { task_id: taskId } = await response.json();
        expect(taskId).toBeTruthy();

        await expect.poll(async () => {
            const task = await fetchWithCookie(`/spatial-calc/tasks/${taskId}`);
            expect(task.status).toBe(200);
            const { status } = await task.json();
            return status;
        }, { interval: 500, timeout: 10_000 }).toBe('COMPLETED');
    }, 15_000);
});
