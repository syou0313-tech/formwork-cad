"use client";

import { ArchitecturePrototype } from '@/components/prototypes/ArchitecturePrototype';

export default function PrototypePage() {
    return (
        <div className="container mx-auto p-4">
            <h1 className="text-2xl font-bold mb-6">Prototype Verification</h1>
            <ArchitecturePrototype />
        </div>
    );
}
