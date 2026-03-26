
// Mock Canvas Controller Logic for Layer Toggling
class MockController {
    constructor() {
        this.objects = [
            { type: 'rect', category: 'column', visible: true },
            { type: 'line', category: 'wall', visible: true },
            { type: 'rect', category: 'slab', visible: true },
            { type: 'text', text: 'Label', visible: true } // Text usually has no category, check type
        ];
    }

    toggleLayer(category, visible) {
        this.objects.forEach(obj => {
            let match = false;
            if (category === 'text' && obj.type === 'text') match = true;
            else if (obj.category === category) match = true;

            if (match) {
                obj.visible = visible;
            }
        });
    }
}

// TEST CASES
console.log("Running Layer Logic Tests...");
const ctrl = new MockController();

// Case 1: Hide Columns
ctrl.toggleLayer('column', false);
if (ctrl.objects[0].visible === false && ctrl.objects[1].visible === true) {
    console.log("[PASS] Column hidden successfully.");
} else {
    console.error(`[FAIL] Column visibility check failed.`);
    process.exit(1);
}

// Case 2: Show Columns
ctrl.toggleLayer('column', true);
if (ctrl.objects[0].visible === true) {
    console.log("[PASS] Column shown successfully.");
} else {
    console.error(`[FAIL] Column visibility check failed.`);
    process.exit(1);
}

// Case 3: Hide Text
ctrl.toggleLayer('text', false);
if (ctrl.objects[3].visible === false) {
    console.log("[PASS] Text hidden successfully.");
} else {
    console.error(`[FAIL] Text visibility check failed.`);
    process.exit(1);
}

console.log("All tests passed.");
