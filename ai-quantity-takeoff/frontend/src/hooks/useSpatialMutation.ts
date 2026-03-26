import { useState, useCallback } from 'react';
import { Command } from './useHistory';

interface UseSpatialMutationProps {
    projectId: string | undefined;
    onSuccess?: () => void;
    onError?: (error: any) => void;
    onHistoryPush?: (command: Command) => void;
}

export type MutationStatus = 'idle' | 'loading' | 'success' | 'error';

export function useSpatialMutation({ projectId, onSuccess, onError, onHistoryPush }: UseSpatialMutationProps) {
    const [status, setStatus] = useState<MutationStatus>('idle');
    const [isSaving, setIsSaving] = useState(false);

    const apiBase = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8085';

    /**
     * Update an element (Optimistic UI support included in structure)
     */
    const updateElement = useCallback(async (
        elementId: string,
        elementType: 'column' | 'beam' | 'wall' | 'slab',
        updates: any,
        originalData?: any, // For rollback / Undo
        options: { skipHistory?: boolean } = {}
    ) => {
        if (!projectId) return;

        setStatus('loading');
        setIsSaving(true);
        console.log(`📝 Mutating ${elementType} ${elementId}...`, updates, options.skipHistory ? '(History Skipped)' : '');

        try {
            // Endpoints are plural: /api/spatial/columns/{id}
            const endpoint = `${apiBase}/api/spatial/${elementType}s/${elementId}`;

            const res = await fetch(endpoint, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(updates),
            });

            if (!res.ok) {
                throw new Error(`Failed to update ${elementType}: ${res.statusText}`);
            }

            const data = await res.json();
            console.log(`✅ Mutation success:`, data);

            setStatus('success');
            if (onSuccess) onSuccess();

            // Push to History if enabled and originalData is provided
            if (onHistoryPush && originalData && !options.skipHistory) {
                onHistoryPush({
                    id: `cmd-update-${Date.now()}`,
                    description: `Update ${elementType} ${elementId}`,
                    execute: async () => {
                        console.log(`↪️ Redoing Update ${elementId}`);
                        await updateElement(elementId, elementType, updates, originalData, { skipHistory: true });
                    },
                    undo: async () => {
                        console.log(`↩️ Undoing Update ${elementId}`);
                        // Map originalData back to API format if needed?
                        // Assuming originalData is in API format or compatible partial.
                        await updateElement(elementId, elementType, originalData, updates, { skipHistory: true });
                    },
                    timestamp: Date.now()
                });
            }

            return data;



        } catch (error) {
            console.error(`❌ Mutation failed:`, error);
            setStatus('error');
            if (onError) onError(error);

            // ROLLBACK LOGIC would go here if we were doing optimistic updates locally first
            throw error;
        } finally {
            setIsSaving(false);
            // Reset status after short delay?
            setTimeout(() => setStatus('idle'), 2000);
        }
    }, [projectId, apiBase, onSuccess, onError, onHistoryPush]);

    /**
     * Delete an element
     */
    const deleteElement = useCallback(async (
        elementId: string,
        elementType: 'column' | 'beam' | 'wall' | 'slab'
    ) => {
        if (!projectId) return;

        setStatus('loading');
        setIsSaving(true);

        try {
            const endpoint = `${apiBase}/api/spatial/${elementType}s/${elementId}`;
            const res = await fetch(endpoint, { method: 'DELETE' });

            if (!res.ok) {
                throw new Error(`Failed to delete ${elementType}: ${res.statusText}`);
            }

            console.log(`🗑️ Deletion success`);
            setStatus('success');
            if (onSuccess) onSuccess();

        } catch (error) {
            console.error(`❌ Deletion failed:`, error);
            setStatus('error');
            if (onError) onError(error);
            throw error;
        } finally {
            setIsSaving(false);
            setTimeout(() => setStatus('idle'), 2000);
        }
    }, [projectId, apiBase, onSuccess, onError]);

    return {
        updateElement,
        deleteElement,
        status,
        isSaving
    };
}
