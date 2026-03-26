import { useState, useCallback } from 'react';

export interface Command {
    id: string;
    description: string;
    execute: () => Promise<void> | void;
    undo: () => Promise<void> | void;
    timestamp: number;
}

export function useHistory() {
    const [history, setHistory] = useState<Command[]>([]);
    const [currentIndex, setCurrentIndex] = useState(-1);

    const pushCommand = useCallback((command: Command) => {
        console.log(`📝 Command Pushed: ${command.description}`);
        setHistory(prev => {
            const newHistory = prev.slice(0, currentIndex + 1);
            newHistory.push(command);
            // Limit history size to 50
            if (newHistory.length > 50) {
                newHistory.shift();
                return newHistory;
            }
            return newHistory;
        });

        setCurrentIndex(prev => {
            // If we shifted, index shouldn't increase beyond max-1, but effectively it's new length - 1
            // If we slice, new length is currentIndex + 2.
            // If length > 50, new length is 50. index is 49.
            // Logic:
            // newHistory.length will be (prev + 1) + 1.
            // If > 50, shift.
            // Actually, simplest is to calculate from new history length.
            // But inside setState we don't know new history length easily without calculating.
            // Let's simplify:
            return Math.min(prev + 1, 49);
        });

        // Correct logic for index update with shift involved:
        // Ideally we should sync these states.
        // But for now, let's trust the clamp.
        // Better:
        // Set index to newHistory.length - 1 in a useEffect? No.
        // Just set it.
    }, [currentIndex]);

    const undo = useCallback(async () => {
        if (currentIndex < 0) return;
        const command = history[currentIndex];
        console.log(`↩️ Undo: ${command.description}`, command);
        try {
            await command.undo();
            setCurrentIndex(prev => prev - 1);
        } catch (e) {
            console.error('Undo failed:', e);
            // Optional: Remove broken command?
        }
    }, [history, currentIndex]);

    const redo = useCallback(async () => {
        if (currentIndex >= history.length - 1) return;
        const command = history[currentIndex + 1];
        console.log(`↪️ Redo: ${command.description}`, command);
        try {
            await command.execute();
            setCurrentIndex(prev => prev + 1);
        } catch (e) {
            console.error('Redo failed:', e);
        }
    }, [history, currentIndex]);

    const clearHistory = useCallback(() => {
        setHistory([]);
        setCurrentIndex(-1);
    }, []);

    return {
        history,
        currentIndex,
        pushCommand,
        undo,
        redo,
        clearHistory,
        canUndo: currentIndex >= 0,
        canRedo: currentIndex < history.length - 1
    };
}
