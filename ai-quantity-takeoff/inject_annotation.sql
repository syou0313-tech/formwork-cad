
-- Delete incorrect injection first
DELETE FROM annotations WHERE type = 'rectangle' OR type = 'fabric_json';

-- Insert correct Fabric.js JSON
INSERT INTO annotations (id, drawing_id, type, data, layer_name, confidence) 
VALUES (
    'cccccccc-cccc-cccc-cccc-cccccccccccc',
    'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa', 
    'fabric_json', 
    '{"version": "5.3.0", "objects": [{"type": "rect", "version": "5.3.0", "originX": "left", "originY": "top", "left": 100, "top": 100, "width": 100, "height": 100, "fill": "rgba(255,0,0,0.5)", "stroke": "red", "strokeWidth": 2, "id": "demo_rect", "label": "Demo Column"}]}'::jsonb,
    'all', 
    1.0
);
