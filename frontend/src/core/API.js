/**
 * Core API Service
 * Handles all HTTP communication, error handling, and response standardization.
 */
import { UIManager } from './UIManager.js';

const BASE_URL = '/api';

export const API = {
    /**
     * Generic Fetch Wrapper
     * @param {string} endpoint 
     * @param {Object} options 
     */
    async request(endpoint, options = {}) {
        const url = `${BASE_URL}${endpoint}`;
        const defaultHeaders = {
            'Content-Type': 'application/json',
            // Add Authorization header here if needed
        };

        const config = {
            ...options,
            headers: { ...defaultHeaders, ...options.headers }
        };

        try {
            console.log(`[API] ${config.method || 'GET'} ${url}`);

            const response = await fetch(url, config);

            // Handle Non-200 Responses
            if (!response.ok) {
                const errorData = await response.json().catch(() => ({ detail: response.statusText }));
                throw new Error(errorData.detail || `Request failed with status ${response.status}`);
            }

            // Handle 204 No Content
            if (response.status === 204) {
                return null;
            }

            return await response.json();

        } catch (error) {
            console.error(`[API Error] ${endpoint}:`, error);

            // Centralized Error Notification
            // We can suppress specific errors if passed in options, but default is to notify.
            if (!options.suppressErrorToast) {
                UIManager.showToast(error.message, 'error');
            }

            throw error; // Re-throw to let caller handle specific logic
        }
    },

    get(endpoint) {
        return this.request(endpoint, { method: 'GET' });
    },

    post(endpoint, body) {
        return this.request(endpoint, {
            method: 'POST',
            body: JSON.stringify(body)
        });
    },

    put(endpoint, body) {
        return this.request(endpoint, {
            method: 'PUT',
            body: JSON.stringify(body)
        });
    },

    delete(endpoint) {
        return this.request(endpoint, { method: 'DELETE' });
    },

    async download(endpoint, body, filename) {
        const url = `${BASE_URL}${endpoint}`;
        try {
            const response = await fetch(url, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body)
            });

            if (!response.ok) throw new Error("Download failed");

            const blob = await response.blob();
            const downloadUrl = window.URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = downloadUrl;
            a.download = filename || 'download.xlsx'; // Fallback

            // Try to get filename from content-disposition
            const contentDisposition = response.headers.get('Content-Disposition');
            if (contentDisposition) {
                const match = contentDisposition.match(/filename="?([^"]+)"?/);
                if (match && match[1]) a.download = match[1];
            }

            document.body.appendChild(a);
            a.click();
            document.body.removeChild(a);
            window.URL.revokeObjectURL(downloadUrl);
        } catch (e) {
            UIManager.showToast(e.message, 'error');
            throw e;
        }
    }
};
