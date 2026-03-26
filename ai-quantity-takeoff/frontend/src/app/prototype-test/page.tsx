"use client";

import { ArchitecturePrototype } from '@/components/prototypes/ArchitecturePrototype';

export default function PrototypeTestPage() {
    return (
        <div className="container mx-auto p-4">
            <h1 className="text-2xl font-bold mb-6">Architecture Prototype (Isolated)</h1>
            <p className="mb-4 text-gray-600">Testing PostGIS geometric operations without project context.</p>
            <ArchitecturePrototype />
        </div>
    );
}
