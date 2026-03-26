
import os

file_path = '/app/src/components/FabricCanvas.tsx'

new_toolbar = """            {/* Toolbar */}
            <div className="absolute top-4 left-4 z-10 bg-white p-3 rounded-lg shadow-xl border border-gray-200">
                <div className="flex gap-2">
                    <button
                        onClick={handleSave}
                        disabled={isSaving}
                        className={`p-2 rounded transition-colors ${isSaving ? 'bg-yellow-100' : 'bg-gray-100 hover:bg-gray-200'}`}
                        title="プロジェクトを保存"
                    >
                        <Save className={`w-5 h-5 ${isSaving ? 'animate-pulse text-yellow-600' : 'text-gray-700'}`} />
                    </button>
                    <div className="w-[1px] bg-gray-300 mx-1 h-6 self-center"></div>
                    <button
                        onClick={handleUndo}
                        disabled={historyStep <= 0}
                        className={`p-2 rounded transition-colors ${historyStep <= 0 ? 'opacity-50 cursor-not-allowed bg-gray-50' : 'bg-gray-100 hover:bg-gray-200'}`}
                        title="元に戻す (Ctrl+Z)"
                    >
                        <Undo className="w-5 h-5 text-gray-700" />
                    </button>
                    <button
                        onClick={handleRedo}
                        disabled={historyStep >= history.length - 1}
                        className={`p-2 rounded transition-colors ${historyStep >= history.length - 1 ? 'opacity-50 cursor-not-allowed bg-gray-50' : 'bg-gray-100 hover:bg-gray-200'}`}
                        title="やり直し (Ctrl+Y)"
                    >
                        <Redo className="w-5 h-5 text-gray-700" />
                    </button>
                    <div className="w-[1px] bg-gray-300 mx-1 h-6 self-center"></div>
                    <button
                        onClick={toggleCompareMode}
                        className={`p-2 rounded transition-colors ${isCompareMode ? 'bg-red-100 text-red-700 animate-pulse' : 'bg-gray-100 hover:bg-gray-200'}`}
                        title="変更比較 (初期状態を赤で表示)"
                    >
                        <History className="w-5 h-5" />
                    </button>
                </div>
            </div>

"""

with open(file_path, 'r', encoding='utf-8') as f:
    lines = f.readlines()

start_idx = -1
end_idx = -1

for i, line in enumerate(lines):
    if '{/* Toolbar */}' in line:
        start_idx = i
    if '{/* Fabric Canvas */}' in line:
        end_idx = i
        break

if start_idx != -1 and end_idx != -1:
    print(f"Replacing lines {start_idx} to {end_idx}")
    new_lines = lines[:start_idx] + [new_toolbar] + lines[end_idx:]
    with open(file_path, 'w', encoding='utf-8') as f:
        f.writelines(new_lines)
    print("Successfully updated FabricCanvas.tsx")
else:
    print("Could not find Toolbar or Fabric Canvas markers")
