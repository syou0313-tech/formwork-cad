import { describe, it, expect } from 'vitest';
import { CoordinateService } from './CoordinateService';

describe('CoordinateService', () => {
    const service = new CoordinateService(50, 500, 500); // scale=50px/m, origin=(500,500)

    it('should correctly convert World to Screen (2D)', () => {
        // Center (0,0) -> (500, 500)
        expect(service.worldToScreen({ x: 0, y: 0, z: 0 })).toEqual({ x: 500, y: 500 });

        // East 1m (1,0) -> (550, 500) (Right is +X)
        expect(service.worldToScreen({ x: 1, y: 0, z: 0 })).toEqual({ x: 550, y: 500 });

        // North 1m (0,1) -> (500, 450) (Up is -Y in screen pixels)
        expect(service.worldToScreen({ x: 0, y: 1, z: 0 })).toEqual({ x: 500, y: 450 });
    });

    it('should correctly convert Screen to World (2D)', () => {
        // (500, 500) -> (0,0)
        expect(service.screenToWorld({ x: 500, y: 500 })).toEqual({ x: 0, y: -0, z: 0 });

        // (550, 500) -> (1,0)
        expect(service.screenToWorld({ x: 550, y: 500 })).toEqual({ x: 1, y: -0, z: 0 });

        // (500, 450) -> (0,1)
        expect(service.screenToWorld({ x: 500, y: 450 })).toEqual({ x: 0, y: 1, z: 0 });
    });

    it('should maintain round-trip consistency (2D)', () => {
        const input = { x: 12.345, y: -6.789, z: 0 };
        const screen = service.worldToScreen(input);
        const output = service.screenToWorld(screen);

        expect(output.x).toBeCloseTo(input.x);
        expect(output.y).toBeCloseTo(input.y);
    });

    it('should correctly convert World to Three.js (3D)', () => {
        // Arch(X, Y, Z) -> Three(X, Z, -Y)
        // Y(Depth) -> -Z
        // Z(Height) -> Y

        const input = { x: 10, y: 20, z: 3 }; // 10m East, 20m North, 3m High
        const three = service.worldToThree(input);

        expect(three.x).toBe(10);
        expect(three.y).toBe(3);  // Height becomes Y
        expect(three.z).toBe(-20); // North(Y) becomes -Z(Depth)
    });
});
