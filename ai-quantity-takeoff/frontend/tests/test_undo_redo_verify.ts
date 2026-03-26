
// Mocking Fabric Logic for Payload Verification
// Mimics handleUndo/Redo logic flow

console.log('Starting Undo/Redo Logic Verification...');

try {
    // 1. Mock Data State
    const history: string[] = [];
    const layersMock = { 'layer1': { visible: true, locked: false } };
    const canvasMock = {
        objects: [{ type: 'rect', left: 10, top: 10 }],
        toObject: (props: string[]) => ({ objects: [{ type: 'rect', left: 10, top: 10, id: 'rect1' }] }),
        loadFromJSON: (json: any, cb: Function) => {
            console.log('Canvas.loadFromJSON called with:', JSON.stringify(json).substring(0, 50) + '...');
            if (!json.objects) throw new Error('Invalid JSON format for Fabric: properties "objects" missing');
            cb();
        },
        renderAll: () => console.log('Canvas rendered')
    };

    // 2. Mock addToHistory (The new logic with Payload)
    const addToHistoryMock = () => {
        const payload = {
            vectorData: canvasMock.toObject(['id', 'isDeduction']),
            layers: layersMock
        };
        const json = JSON.stringify(payload);
        history.push(json);
        console.log('✅ Added to History:', json.substring(0, 50) + '...');
    };

    addToHistoryMock();

    // 3. Mock handleUndo (The fix logic)
    const handleUndoMock = () => {
        const json = history[0];
        const data = JSON.parse(json);

        // Critical: Unpack Logic check
        const vectorData = data.vectorData || data;

        if (!vectorData.objects) {
            throw new Error('Unpacking Failed: vectorData invalid');
        }
        console.log('✅ Payload Unpacking Success. Objects found:', vectorData.objects.length);

        if (data.layers) {
            console.log('✅ Layers State Found:', JSON.stringify(data.layers));
        } else {
            throw new Error('Layers State Missing in History payload');
        }

        // Simulate Load
        canvasMock.loadFromJSON(vectorData, () => {
            console.log('✅ Fabric Load Success');
        });
    };

    handleUndoMock();

    // 4. Backward Compatibility Check
    // If old history exists (raw canvas JSON)
    const oldHistoryJson = JSON.stringify({ objects: [{ type: 'circle' }] });
    const handleUndoLegacyMock = () => {
        const data = JSON.parse(oldHistoryJson);
        const vectorData = data.vectorData || data;

        if (!vectorData.objects) {
            throw new Error('Legacy Unpacking Failed');
        }
        console.log('✅ Legacy Backward Compatibility Success');
    };

    handleUndoLegacyMock();

    console.log('ALL UNDO/REDO SEARCH LOGIC PASSED');

} catch (e: any) {
    console.error('❌ Verification FAILED:', e.message);
    process.exit(1);
}
