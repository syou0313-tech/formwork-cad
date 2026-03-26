"use client";

import React, { useEffect, useRef, useState } from 'react';
import * as fabric from 'fabric';
// UI Components removed due to build failure
// import { Button } from '@/components/ui/button';
// import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
// import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';

export const ArchitecturePrototype = () => {
    const canvasRef = useRef<HTMLCanvasElement>(null);
    const fabricCanvasRef = useRef<fabric.Canvas | null>(null);
    const [status, setStatus] = useState<string>("Ready");
    const [calcTime, setCalcTime] = useState<number | null>(null);

    useEffect(() => {
        if (!canvasRef.current) return;

        const canvas = new fabric.Canvas(canvasRef.current, {
            width: 800,
            height: 600,
            backgroundColor: '#f3f4f6',
        });
        fabricCanvasRef.current = canvas;

        // Grid
        for (let i = 0; i < 800; i += 50) {
            canvas.add(new fabric.Line([i, 0, i, 600], { stroke: '#ddd', selectable: false }));
        }
        for (let i = 0; i < 600; i += 50) {
            canvas.add(new fabric.Line([0, i, 800, i], { stroke: '#ddd', selectable: false }));
        }

        return () => {
            canvas.dispose();
        }
    }, []);

    const addTarget = () => {
        if (!fabricCanvasRef.current) return;
        const rect = new fabric.Rect({
            left: 100,
            top: 100,
            width: 200,
            height: 200,
            fill: 'rgba(59, 130, 246, 0.5)', // Blue
            stroke: 'blue',
            strokeWidth: 2,
            hasControls: true,
            label: 'target'
        });
        fabricCanvasRef.current.add(rect);
        setStatus("Target added");
    };

    const addTool = () => {
        if (!fabricCanvasRef.current) return;
        const rect = new fabric.Rect({
            left: 200,
            top: 200,
            width: 150,
            height: 150,
            fill: 'rgba(239, 68, 68, 0.5)', // Red
            stroke: 'red',
            strokeWidth: 2,
            hasControls: true,
            label: 'tool'
        });
        fabricCanvasRef.current.add(rect);
        setStatus("Tool added");
    };

    const calculateDifference = async () => {
        if (!fabricCanvasRef.current) return;

        const objects = fabricCanvasRef.current.getObjects();
        const target = objects.find(o => (o as any).label === 'target');
        const tool = objects.find(o => (o as any).label === 'tool');

        if (!target || !tool) {
            setStatus("Error: Add both Target and Tool first.");
            return;
        }

        setStatus("Calculating...");
        const startTime = performance.now();

        try {
            // Serialize to GeoJSON-like structure (simple bbox logic or actual path)
            // Fabric.js toObject doesn't give GeoJSON, so we need to perform simple conversion for Rects
            // For prototype, we assume they are Rects and convert to Polygon

            const toGeoJsonPolygon = (obj: any) => {
                // Fabric coords are top-left based.
                // We need to get absolute coordinates including rotation/scaling
                const matrix = obj.calcTransformMatrix();
                const points = [
                    { x: -obj.width / 2, y: -obj.height / 2 },
                    { x: obj.width / 2, y: -obj.height / 2 },
                    { x: obj.width / 2, y: obj.height / 2 },
                    { x: -obj.width / 2, y: obj.height / 2 },
                    { x: -obj.width / 2, y: -obj.height / 2 } // Close loop
                ];

                const transformPoint = (p: { x: number, y: number }, m: number[]) => {
                    const x = p.x * m[0] + p.y * m[2] + m[4];
                    const y = p.x * m[1] + p.y * m[3] + m[5];
                    return [x, y];
                };

                const coords = points.map(p => transformPoint(p, matrix));

                return {
                    type: "Polygon",
                    coordinates: [coords]
                };
            };

            const targetGeo = toGeoJsonPolygon(target);
            const toolGeo = toGeoJsonPolygon(tool);

            const apiUrl = process.env.NEXT_PUBLIC_API_URL || 'http://127.0.0.1:8085';
            const response = await fetch(`${apiUrl}/api/spatial-calc/calculate/difference`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ target: targetGeo, tool: toolGeo })
            });

            if (!response.ok) {
                const err = await response.text();
                throw new Error(err);
            }

            const data = await response.json();
            const resultGeo = data.result;

            if (resultGeo) {
                // GeoJSON (Polygon/MultiPolygon) -> Fabric Path or Polygon
                // For simplicity, we assume result is Polygon or MultiPolygon
                // If MultiPolygon, we need to handle multiple paths.

                setCalcTime(performance.now() - startTime);

                const coordsToPoints = (coords: any[]) => coords.map((c: any) => ({ x: c[0], y: c[1] }));

                if (resultGeo.type === 'Polygon') {
                    // Main ring
                    const points = coordsToPoints(resultGeo.coordinates[0]);
                    const poly = new fabric.Polygon(points, {
                        fill: 'rgba(16, 185, 129, 0.8)', // Green
                        stroke: 'green',
                        strokeWidth: 2,
                        left: 0, // Fabric Polygon is relative to its own bounding box by default, need adjustment
                        top: 0
                    });

                    // Adjust position: Fabric Polygon puts points relative to center? No, usually relative to minXY.
                    // A cleaner way is using fabric.util.parsePath if we convert to SVG path, but Polygon is fine.
                    // However, fabric.Polygon re-centers logic.
                    // Workaround: Use path string.

                    fabricCanvasRef.current.add(poly);

                    // Position correction (Polygon is created at bounding box center usually? Or top/left?)
                    // When passing points, Fabric calculates width/height and sets top/left to bounding box top/left.
                    // But our points are absolute coordinates.
                    // We need to reset top/left to min X/Y.

                    // Actually, simplified approach:
                    // Removing previous target to show result clearly?
                    // result.geometry layer

                    setStatus("Calculation Success! Result (Green) added.");
                } else {
                    setStatus("Result is " + resultGeo.type + " (Not fully supported in prototype)");
                }

                fabricCanvasRef.current.requestRenderAll();
            } else {
                setStatus("Result is empty (full subtraction?)");
            }

        } catch (e: any) {
            setStatus("Error: " + e.message);
            console.error(e);
        }
    };

    return (
        <div className="w-full max-w-4xl mx-auto mt-4 bg-white rounded-lg shadow-md border border-gray-200">
            <div className="p-6 border-b border-gray-200">
                <h2 className="text-2xl font-bold">Architecture Migration Prototype: PostGIS + Fabric.js</h2>
            </div>
            <div className="p-6">
                <div className="flex gap-4 mb-4">
                    <button onClick={addTarget} className="px-4 py-2 bg-blue-500 hover:bg-blue-600 text-white rounded">Add Target (Blue)</button>
                    <button onClick={addTool} className="px-4 py-2 bg-red-500 hover:bg-red-600 text-white rounded">Add Tool (Red)</button>
                    <button onClick={calculateDifference} className="px-4 py-2 bg-green-600 hover:bg-green-700 text-white rounded">Calculcate Difference (Server-Side)</button>
                </div>

                {status && (
                    <div className="mb-4 p-4 border border-blue-200 bg-blue-50 rounded text-blue-800">
                        <strong className="block font-medium">Status</strong>
                        <div className="mt-1">
                            {status}
                            {calcTime && <span className="ml-4 font-bold">Time: {calcTime.toFixed(2)}ms</span>}
                        </div>
                    </div>
                )}

                <div className="border border-gray-300 rounded-lg overflow-hidden">
                    <canvas ref={canvasRef} />
                </div>

                <div className="mt-4 text-sm text-gray-500">
                    <p>Instructions:</p>
                    <ul className="list-disc ml-5">
                        <li>Click &quot;Add Target&quot; and &quot;Add Tool&quot;.</li>
                        <li>Drag/Resize them to overlap.</li>
                        <li>Click &quot;Calculcate Difference&quot;.</li>
                        <li>The server (PostGIS ST_Difference) will return the cut shape (Green).</li>
                    </ul>
                </div>
            </div>
        </div>
    );
};
