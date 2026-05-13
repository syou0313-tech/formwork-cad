'use client';

import React from 'react';
import { coordinateService } from '@/services/CoordinateService';
import { useProjectStore, Member } from '@/store/useProjectStore';

interface CoordinateDebugSectionProps {
    member: Member;
}

export const CoordinateDebugSection = ({ member }: CoordinateDebugSectionProps) => {
    const origin = coordinateService.getOrigin();
    const scale = coordinateService.getScale();

    const world = { x: member.pos_x, y: member.pos_y, z: member.pos_z };
    const screen = coordinateService.worldToScreen(world);
    const three = coordinateService.worldToThree(world);

    return (
        <div className="p-4 border-b border-border">
            <h4 className="text-xs text-gray-400 uppercase tracking-wider mb-3">
                座標系検証
            </h4>
            <div className="space-y-2 text-xs font-mono">
                <div className="flex justify-between">
                    <span className="text-gray-500">Scale</span>
                    <span>{scale} px/m</span>
                </div>
                <div className="flex justify-between">
                    <span className="text-gray-500">Origin</span>
                    <span>({origin.x}, {origin.y})</span>
                </div>
                <div className="border-t border-zinc-700 pt-2 mt-2">
                    <div className="text-gray-400 mb-1">建築座標 (DB)</div>
                    <div className="flex justify-between">
                        <span className="text-gray-500">X/Y/Z</span>
                        <span>{world.x.toFixed(3)} / {world.y.toFixed(3)} / {world.z.toFixed(3)}</span>
                    </div>
                </div>
                <div className="border-t border-zinc-700 pt-2">
                    <div className="text-gray-400 mb-1">2D (Fabric.js)</div>
                    <div className="flex justify-between">
                        <span className="text-gray-500">X/Y</span>
                        <span>{screen.x.toFixed(1)} / {screen.y.toFixed(1)} px</span>
                    </div>
                </div>
                <div className="border-t border-zinc-700 pt-2">
                    <div className="text-gray-400 mb-1">3D (Three.js)</div>
                    <div className="flex justify-between">
                        <span className="text-gray-500">X/Y/Z</span>
                        <span>{three.x.toFixed(3)} / {three.y.toFixed(3)} / {three.z.toFixed(3)}</span>
                    </div>
                </div>
                <div className="border-t border-zinc-700 pt-2">
                    <div className="text-gray-400 mb-1">寸法 (m)</div>
                    <div className="flex justify-between">
                        <span className="text-gray-500">W/H/D</span>
                        <span>{(member.width || 0).toFixed(3)} / {(member.height || 0).toFixed(3)} / {(member.depth || 0).toFixed(3)}</span>
                    </div>
                </div>
            </div>
        </div>
    );
};
