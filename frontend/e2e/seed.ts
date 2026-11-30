import { request } from '@playwright/test';
import { projectName } from './fixture';

export default async function seed() {
    const api = await request.newContext({ baseURL: process.env.E2E_API_URL });
    try {
        const login = await api.post('/api/auth/login', {
            data: { email: process.env.E2E_EMAIL, password: process.env.E2E_PASSWORD },
        });
        if (!login.ok()) throw new Error(`隔離利用者のログイン失敗: HTTP ${login.status()}`);

        const project = await api.post('/api/projects', { data: { name: projectName } });
        if (!project.ok()) throw new Error(`合成案件の作成失敗: HTTP ${project.status()}`);
        const { id, floors } = await project.json();
        for (const [index, type] of ['COL', 'GIR'].entries()) {
            const member = await api.post(`/api/floors/${floors[0].id}/members`, {
                data: {
                    name: `試験部材${index + 1}`, type,
                    width: 0.5, depth: 0.5, height: 3,
                    pos_x: index * 10, pos_y: 0, pos_z: 0,
                },
            });
            if (!member.ok()) throw new Error(`合成部材の作成失敗: HTTP ${member.status()}`);
        }
        process.env.E2E_PROJECT_ID = id;
    } finally {
        await api.dispose();
    }
}
