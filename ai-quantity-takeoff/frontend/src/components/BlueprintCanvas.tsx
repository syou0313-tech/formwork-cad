'use client';

import React, { useRef, useState, useEffect } from 'react';
import { Stage, Layer, Image as KonvaImage, Rect, Line, Text, Group, Circle } from 'react-konva';
import useImage from 'use-image';
import { ZoomIn, ZoomOut, Move, Square, Maximize2 } from 'lucide-react';

interface Point {
    x: number;
    y: number;
}

interface Annotation {
    id: string;
    type: 'polygon' | 'rectangle';
    points: number[];  // [x1, y1, x2, y2, ...] for polygon or [x, y, width, height] for rectangle
    confidence: number;  // 0.0-1.0
    label: string;
    editable: boolean;
}

interface BlueprintCanvasProps {
    imageUrl: string;
    annotations: Annotation[];
    onAnnotationUpdate?: (id: string, newPoints: number[]) => void;
    onAnnotationAdd?: (annotation: Annotation) => void;
    onAnnotationDelete?: (id: string) => void;
}

export default function BlueprintCanvas({
    imageUrl,
    annotations,
    onAnnotationUpdate,
    onAnnotationAdd,
    onAnnotationDelete
}: BlueprintCanvasProps) {
    const [image] = useImage(imageUrl);
    const [selectedId, setSelectedId] = useState<string | null>(null);
    const [stageScale, setStageScale] = useState(1);
    const [stagePos, setStagePos] = useState({ x: 0, y: 0 });
    const [tool, setTool] = useState<'select' | 'pan' | 'rectangle'>('select');
    const [dimensions, setDimensions] = useState({ width: 800, height: 600 });
    const stageRef = useRef<any>(null);

    // Handle window resize and initial dimensions
    useEffect(() => {
        const updateDimensions = () => {
            setDimensions({
                width: window.innerWidth,
                height: window.innerHeight
            });
        };

        updateDimensions();
        window.addEventListener('resize', updateDimensions);
        return () => window.removeEventListener('resize', updateDimensions);
    }, []);

    // Zoom with mouse wheel
    const handleWheel = (e: any) => {
        e.evt.preventDefault();
        const scaleBy = 1.1;
        const stage = e.target.getStage();
        const oldScale = stage.scaleX();
        const pointer = stage.getPointerPosition();

        const mousePointTo = {
            x: (pointer.x - stage.x()) / oldScale,
            y: (pointer.y - stage.y()) / oldScale,
        };

        const newScale = e.evt.deltaY < 0 ? oldScale * scaleBy : oldScale / scaleBy;

        // Limit zoom range
        const clampedScale = Math.max(0.1, Math.min(10, newScale));

        setStageScale(clampedScale);
        setStagePos({
            x: pointer.x - mousePointTo.x * clampedScale,
            y: pointer.y - mousePointTo.y * clampedScale,
        });
    };

    // Confidence-based color
    const getConfidenceColor = (confidence: number): string => {
        if (confidence >= 0.9) return '#10b981'; // Green - High confidence
        if (confidence >= 0.7) return '#f59e0b'; // Yellow - Medium confidence
        return '#ef4444'; // Red - Low confidence
    };

    // Zoom controls
    const handleZoomIn = () => {
        const newScale = Math.min(10, stageScale * 1.2);
        setStageScale(newScale);
    };

    const handleZoomOut = () => {
        const newScale = Math.max(0.1, stageScale / 1.2);
        setStageScale(newScale);
    };

    const handleResetView = () => {
        setStageScale(1);
        setStagePos({ x: 0, y: 0 });
    };

    return (
        <div className="relative w-full h-screen bg-gray-900">
            {/* Toolbar */}
            <div className="absolute top-4 left-4 z-10 bg-white p-3 rounded-lg shadow-xl border border-gray-200">
                <div className="flex flex-col gap-2">
                    <div className="flex gap-2">
                        <button
                            onClick={() => setTool('select')}
                            className={`p-2 rounded transition-colors ${tool === 'select' ? 'bg-blue-600 text-white' : 'bg-gray-100 hover:bg-gray-200'
                                }`}
                            title="Select Tool"
                        >
                            <Move className="w-5 h-5" />
                        </button>
                        <button
                            onClick={() => setTool('rectangle')}
                            className={`p-2 rounded transition-colors ${tool === 'rectangle' ? 'bg-blue-600 text-white' : 'bg-gray-100 hover:bg-gray-200'
                                }`}
                            title="Rectangle Tool"
                        >
                            <Square className="w-5 h-5" />
                        </button>
                    </div>

                    <div className="border-t border-gray-300 my-1"></div>

                    <div className="flex gap-2">
                        <button
                            onClick={handleZoomIn}
                            className="p-2 bg-gray-100 rounded hover:bg-gray-200 transition-colors"
                            title="Zoom In"
                        >
                            <ZoomIn className="w-5 h-5" />
                        </button>
                        <button
                            onClick={handleZoomOut}
                            className="p-2 bg-gray-100 rounded hover:bg-gray-200 transition-colors"
                            title="Zoom Out"
                        >
                            <ZoomOut className="w-5 h-5" />
                        </button>
                        <button
                            onClick={handleResetView}
                            className="p-2 bg-gray-100 rounded hover:bg-gray-200 transition-colors"
                            title="Reset View"
                        >
                            <Maximize2 className="w-5 h-5" />
                        </button>
                    </div>

                    <div className="text-xs text-gray-600 text-center mt-1">
                        {(stageScale * 100).toFixed(0)}%
                    </div>
                </div>
            </div>

            {/* Legend */}
            <div className="absolute top-4 right-4 z-10 bg-white p-4 rounded-lg shadow-xl border border-gray-200">
                <h3 className="font-bold mb-3 text-sm">AI Confidence</h3>
                <div className="space-y-2 text-xs">
                    <div className="flex items-center gap-2">
                        <div className="w-4 h-4 bg-green-500 rounded border border-green-600"></div>
                        <span>High (90-100%)</span>
                    </div>
                    <div className="flex items-center gap-2">
                        <div className="w-4 h-4 bg-yellow-500 rounded border border-yellow-600"></div>
                        <span>Medium (70-89%)</span>
                    </div>
                    <div className="flex items-center gap-2">
                        <div className="w-4 h-4 bg-red-500 rounded border border-red-600"></div>
                        <span>Low (&lt;70%)</span>
                    </div>
                </div>

                <div className="mt-4 pt-3 border-t border-gray-200">
                    <div className="text-xs text-gray-600">
                        <div>Annotations: {annotations.length}</div>
                        <div className="mt-1">
                            Low Confidence: {annotations.filter(a => a.confidence < 0.7).length}
                        </div>
                    </div>
                </div>
            </div>

            {/* Konva Stage */}
            <Stage
                ref={stageRef}
                width={dimensions.width}
                height={dimensions.height}
                scaleX={stageScale}
                scaleY={stageScale}
                x={stagePos.x}
                y={stagePos.y}
                onWheel={handleWheel}
                draggable={tool === 'select'}
            >
                {/* Background Image Layer */}
                <Layer>
                    {image && <KonvaImage image={image} />}
                </Layer>

                {/* Annotations Layer */}
                <Layer>
                    {annotations.map((annotation) => {
                        const color = getConfidenceColor(annotation.confidence);
                        const isSelected = selectedId === annotation.id;

                        if (annotation.type === 'rectangle') {
                            const [x, y, width, height] = annotation.points;
                            return (
                                <Group key={annotation.id}>
                                    <Rect
                                        x={x}
                                        y={y}
                                        width={width}
                                        height={height}
                                        stroke={color}
                                        strokeWidth={isSelected ? 3 : 2}
                                        fill={`${color}15`}
                                        onClick={() => setSelectedId(annotation.id)}
                                        onTap={() => setSelectedId(annotation.id)}
                                    />
                                    <Text
                                        x={x}
                                        y={y - 25}
                                        text={`${annotation.label} (${(annotation.confidence * 100).toFixed(0)}%)`}
                                        fontSize={16}
                                        fill={color}
                                        fontStyle="bold"
                                        shadowColor="white"
                                        shadowBlur={4}
                                        shadowOpacity={0.8}
                                    />
                                </Group>
                            );
                        }

                        if (annotation.type === 'polygon') {
                            return (
                                <Group key={annotation.id}>
                                    <Line
                                        points={annotation.points}
                                        stroke={color}
                                        strokeWidth={isSelected ? 3 : 2}
                                        fill={`${color}15`}
                                        closed
                                        onClick={() => setSelectedId(annotation.id)}
                                        onTap={() => setSelectedId(annotation.id)}
                                    />

                                    {/* Vertex handles for polygon (only when selected and editable) */}
                                    {isSelected && annotation.editable && annotation.points.map((_, i) => {
                                        if (i % 2 === 0) {
                                            const x = annotation.points[i];
                                            const y = annotation.points[i + 1];
                                            return (
                                                <Circle
                                                    key={`vertex-${i}`}
                                                    x={x}
                                                    y={y}
                                                    radius={6 / stageScale}  // Scale-independent size
                                                    fill="white"
                                                    stroke={color}
                                                    strokeWidth={2 / stageScale}
                                                    draggable
                                                    onDragMove={(e) => {
                                                        if (onAnnotationUpdate) {
                                                            const newPoints = [...annotation.points];
                                                            newPoints[i] = e.target.x();
                                                            newPoints[i + 1] = e.target.y();
                                                            onAnnotationUpdate(annotation.id, newPoints);
                                                        }
                                                    }}
                                                />
                                            );
                                        }
                                        return null;
                                    })}

                                    {/* Label */}
                                    {annotation.points.length >= 2 && (
                                        <Text
                                            x={annotation.points[0]}
                                            y={annotation.points[1] - 25}
                                            text={`${annotation.label} (${(annotation.confidence * 100).toFixed(0)}%)`}
                                            fontSize={16}
                                            fill={color}
                                            fontStyle="bold"
                                            shadowColor="white"
                                            shadowBlur={4}
                                            shadowOpacity={0.8}
                                        />
                                    )}
                                </Group>
                            );
                        }

                        return null;
                    })}
                </Layer>
            </Stage>

            {/* Instructions */}
            <div className="absolute bottom-4 left-4 z-10 bg-black bg-opacity-75 text-white px-4 py-2 rounded-lg text-sm">
                <div className="flex gap-4">
                    <span>🖱️ Scroll: Zoom</span>
                    <span>✋ Drag: Pan</span>
                    <span>🎯 Click: Select</span>
                </div>
            </div>
        </div>
    );
}
