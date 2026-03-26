/**
 * Project Service
 * Domain specific logic for Projects
 */
import { API } from '../../core/API.js';

export const ProjectService = {
    async getAll() {
        const res = await API.get('/projects/');
        return res.projects || [];
    },

    async getById(id) {
        return await API.get(`/projects/${id}`);
    },

    async create(data) {
        // Validation could go here
        return await API.post('/projects/', data);
    },

    async update(id, data) {
        return await API.put(`/projects/${id}`, data);
    },

    async delete(id) {
        return await API.delete(`/projects/${id}`);
    }
};
