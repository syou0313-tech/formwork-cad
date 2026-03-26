
import { state } from './state.js';
import * as UI from './ui.js';

export async function loadProjects() {
    try {
        const response = await api.getProjects(); // api is global
        const projects = response.projects || [];
        state.projects = projects; // Update global state

        const container = document.getElementById('projects-list');
        if (container) {
            container.innerHTML = projects.map(p => components.projectCard(p)).join('');
        }

        // プロジェクト選択ドロップダウンも更新
        const select = document.getElementById('project-select');
        if (select) {
            select.innerHTML = '<option value="">プロジェクトを選択...</option>' +
                projects.map(p => `<option value="${p.id}">${p.name}</option>`).join('');
        }
    } catch (error) {
        UI.showToast('プロジェクト読み込みエラー:');
        UI.showToast('プロジェクトの読み込みに失敗しました');
        console.error(error);
    }
}

export function showProjectForm(projectOrId = null) {
    // Eventオブジェクトが渡された場合はnull（新規作成）として扱う
    if (projectOrId instanceof Event) {
        projectOrId = null;
    }

    let project = projectOrId;

    // IDが渡された場合はプロジェクトを検索
    if (projectOrId && typeof projectOrId !== 'object') {
        project = state.projects.find(p => p.id == projectOrId);
    }

    UI.showModal(components.projectForm(project));

    // モーダル表示後にイベントリスナーを設定
    setTimeout(() => {
        const form = document.getElementById('project-form');
        if (form) {
            // Note: submitProjectForm needs to be bound to this module or imported
            form.addEventListener('submit', (e) => submitProjectForm(e, (project && project.id) || null));
        }
    }, 100);
}

export async function submitProjectForm(event, projectId) {
    event.preventDefault();
    const formData = new FormData(event.target);
    const data = Object.fromEntries(formData.entries());

    try {
        if (projectId) {
            await api.updateProject(projectId, data);
            UI.showToast('プロジェクトを更新しました');
        } else {
            await api.createProject(data);
            UI.showToast('プロジェクトを作成しました');
        }
        UI.closeModal();
        await loadProjects();
    } catch (error) {
        UI.showToast('プロジェクト保存エラー:');
        UI.showToast('保存に失敗しました');
    }
}

export async function deleteProject(id, event) {
    if (event) {
        event.preventDefault();
        event.stopPropagation();
    }

    if (!confirm('このプロジェクトを削除しますか？\n削除すると積算データも全て削除されます。')) return;

    try {
        await api.deleteProject(id);
        UI.showToast('プロジェクトを削除しました');
        await loadProjects();
    } catch (error) {
        UI.showToast('削除エラー:');
        UI.showToast('削除に失敗しました');
        return;
    }
}

export function selectProject(id) {
    state.currentProjectId = id;
    UI.showToast('プロジェクトを選択しました');
    const cards = document.querySelectorAll('.project-card');
    cards.forEach(c => c.classList.remove('active'));
    const target = document.querySelector(`.project-card[data-id="${id}"]`);
    if (target) target.classList.add('active');
}
