
const fs = require('fs');
const path = '/app/src/components/FabricCanvas.tsx';

const newToolbar = `            {/* Toolbar */}
            <div className="absolute top-4 left-4 z-10 bg-white p-3 rounded-lg shadow-xl border border-gray-200">
                <div className="flex gap-2">
                    <button
                        onClick={handleSave}
                        disabled={isSaving}
                        className={\`p-2 rounded transition-colors \${isSaving ? 'bg-yellow-100' : 'bg-gray-100 hover:bg-gray-200'}\`}
                        title="プロジェクトを保存"
                    >
                        <Save className={\`w-5 h-5 \${isSaving ? 'animate-pulse text-yellow-600' : 'text-gray-700'}\`} />
                    </button>
                    <div className="w-[1px] bg-gray-300 mx-1 h-6 self-center"></div>
                    <button
                        onClick={handleUndo}
                        disabled={historyStep <= 0}
                        className={\`p-2 rounded transition-colors \${historyStep <= 0 ? 'opacity-50 cursor-not-allowed bg-gray-50' : 'bg-gray-100 hover:bg-gray-200'}\`}
                        title="元に戻す (Ctrl+Z)"
                    >
                        <Undo className="w-5 h-5 text-gray-700" />
                    </button>
                    <button
                        onClick={handleRedo}
                        disabled={historyStep >= history.length - 1}
                        className={\`p-2 rounded transition-colors \${historyStep >= history.length - 1 ? 'opacity-50 cursor-not-allowed bg-gray-50' : 'bg-gray-100 hover:bg-gray-200'}\`}
                        title="やり直し (Ctrl+Y)"
                    >
                        <Redo className="w-5 h-5 text-gray-700" />
                    </button>
                    <div className="w-[1px] bg-gray-300 mx-1 h-6 self-center"></div>
                    <button
                        onClick={toggleCompareMode}
                        className={\`p-2 rounded transition-colors \${isCompareMode ? 'bg-red-100 text-red-700 animate-pulse' : 'bg-gray-100 hover:bg-gray-200'}\`}
                        title="変更比較 (初期状態を赤で表示)"
                    >
                        <History className="w-5 h-5" />
                    </button>
                </div>
            </div>

`;

try {
    const data = fs.readFileSync(path, 'utf8');
    const lines = data.split('\n');

    let startIdx = -1;
    let endIdx = -1;

    for (let i = 0; i < lines.length; i++) {
        if (lines[i].includes('{/* Toolbar */}')) {
            startIdx = i;
        }
        if (lines[i].includes('{/* Fabric Canvas */}')) {
            endIdx = i;
            break;
        }
    }

    if (startIdx !== -1 && endIdx !== -1) {
        console.log(`Replacing lines ${startIdx} to ${endIdx}`);
        // Keep lines before startIdx
        const before = lines.slice(0, startIdx);
        // Keep lines from endIdx onwards
        const after = lines.slice(endIdx);

        const newContent = before.join('\n') + '\n' + newToolbar + after.join('\n');
        fs.writeFileSync(path, newContent, 'utf8');
        console.log('Successfully updated FabricCanvas.tsx');
    } else {
        console.error('Could not find Toolbar or Fabric Canvas markers');
        process.exit(1);
    }
} catch (err) {
    console.error(err);
    process.exit(1);
}
