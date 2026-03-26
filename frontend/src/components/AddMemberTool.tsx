import React from 'react';

interface AddMemberToolProps {
    isActive: boolean;
    onClose: () => void;
}

export const AddMemberTool: React.FC<AddMemberToolProps> = ({ isActive, onClose }) => {
    // For the MVP, we'll actually put the logic inside FabricCanvas and just control it via a "Mode".
    // This component will be the "UI Panel" that activates the mode.

    if (!isActive) return null;

    return (
        <div className="absolute top-4 left-1/2 transform -translate-x-1/2 bg-gray-800 text-white px-4 py-2 rounded shadow-lg border border-amber-500 z-50 flex items-center gap-4 animate-in fade-in slide-in-from-top-2">
            <div className="flex flex-col">
                <span className="font-bold text-amber-400">⚡ Ghost Creation Mode</span>
                <span className="text-xs text-gray-300">Click on Grid Intersections to add COLUMNS</span>
            </div>

            <div className="h-8 w-px bg-gray-600 mx-2"></div>

            <button
                onClick={onClose}
                className="px-3 py-1 bg-gray-700 hover:bg-gray-600 rounded text-sm transition-colors"
            >
                Exit
            </button>
        </div>
    );
};
