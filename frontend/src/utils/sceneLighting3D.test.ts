import * as THREE from 'three';
import { describe, expect, it, vi } from 'vitest';
import { addLights, applyEnvironment, configureRenderer, MAX_PIXEL_RATIO } from './sceneLighting3D';

const fakeRenderer = () => ({
    outputColorSpace: '', toneMapping: THREE.NoToneMapping as THREE.ToneMapping, toneMappingExposure: 0,
    setPixelRatio: vi.fn(),
});

/** 面の向きごとの、灯りだけの明るさ（環境は除く。灯りの式は three の既定: 強さ×余弦、半球光は上向きの割合で空と地面を混ぜる） */
function faceLight(scene: THREE.Scene, normal: THREE.Vector3): number {
    let sum = 0;
    scene.traverse(o => {
        if (o instanceof THREE.HemisphereLight) {
            const weight = 0.5 * normal.dot(o.position.clone().normalize()) + 0.5;
            sum += o.intensity * THREE.MathUtils.lerp(o.groundColor.getHSL({ h: 0, s: 0, l: 0 }).l, o.color.getHSL({ h: 0, s: 0, l: 0 }).l, weight);
        } else if (o instanceof THREE.DirectionalLight) {
            sum += o.intensity * Math.max(0, normal.dot(o.position.clone().sub(o.target.position).normalize()));
        } else if (o instanceof THREE.AmbientLight) {
            sum += o.intensity;
        }
    });
    return sum;
}
const N = {
    top: new THREE.Vector3(0, 1, 0), bottom: new THREE.Vector3(0, -1, 0),
    east: new THREE.Vector3(1, 0, 0), west: new THREE.Vector3(-1, 0, 0),
    south: new THREE.Vector3(0, 0, 1), north: new THREE.Vector3(0, 0, -1),
};

describe('3D の描画器の設定', () => {
    it('色の空間は sRGB・トーンマップは Neutral', () => {
        const renderer = fakeRenderer();
        configureRenderer(renderer as never, 1);
        expect(renderer.outputColorSpace).toBe(THREE.SRGBColorSpace);
        expect(renderer.toneMapping).toBe(THREE.NeutralToneMapping);
        expect(renderer.toneMappingExposure).toBeGreaterThan(0);
    });

    it.each([[1, 1], [1.5, 1.5], [2, 2], [3, 2]])('画素の比 %s は %s で描く（上限 2）', (device, expected) => {
        const renderer = fakeRenderer();
        configureRenderer(renderer as never, device);
        expect(renderer.setPixelRatio).toHaveBeenCalledWith(expected);
        expect(MAX_PIXEL_RATIO).toBe(2);
    });

    it('画素の比が取れない時は 1 で描く', () => {
        const renderer = fakeRenderer();
        configureRenderer(renderer as never, undefined);
        expect(renderer.setPixelRatio).toHaveBeenCalledWith(1);
    });
});

describe('3D の灯り', () => {
    it('半球光 1・主の平行光 1・反対側の弱い補助光 1', () => {
        const scene = new THREE.Scene();
        addLights(scene);
        const lights: THREE.Light[] = [];
        scene.traverse(o => { if (o instanceof THREE.Light) lights.push(o); });
        const hemi = lights.filter(l => l instanceof THREE.HemisphereLight);
        const suns = lights.filter(l => l instanceof THREE.DirectionalLight).sort((a, b) => b.intensity - a.intensity);
        expect([lights.length, hemi.length, suns.length]).toEqual([3, 1, 2]);
        expect(suns[1].intensity).toBeLessThan(suns[0].intensity / 2);
        // 補助光は主の光の反対側から（横の向きが逆）
        expect(suns[0].position.x * suns[1].position.x).toBeLessThan(0);
        expect(suns[0].position.z * suns[1].position.z).toBeLessThan(0);
        expect(suns.every(s => s.position.y > 0)).toBe(true);
    });

    it('上の面が一番明るく、隣り合う横の面どうしの明るさも違う（角が読める）', () => {
        const scene = new THREE.Scene();
        addLights(scene);
        const top = faceLight(scene, N.top);
        const sides = [N.east, N.south, N.west, N.north].map(n => faceLight(scene, n));
        sides.forEach(side => expect(side).toBeLessThan(top * 0.9));
        sides.forEach((side, i) => {
            const next = sides[(i + 1) % 4];
            expect(Math.abs(side - next) / Math.max(side, next)).toBeGreaterThan(0.1);
        });
    });

    it('光の当たらない面も真っ暗にしない', () => {
        const scene = new THREE.Scene();
        addLights(scene);
        Object.values(N).forEach(n => expect(faceLight(scene, n)).toBeGreaterThan(faceLight(scene, N.top) * 0.15));
    });
});

describe('3D の環境', () => {
    it('環境を貼り、片付けで環境と作るための物を全部捨てる', () => {
        const scene = new THREE.Scene();
        const texture = new THREE.Texture();
        const target = { texture, dispose: vi.fn() };
        const generator = { fromScene: vi.fn(() => target), dispose: vi.fn() };
        const remove = applyEnvironment(generator as never, scene);
        expect(scene.environment).toBe(texture);
        expect(scene.environmentIntensity).toBeGreaterThan(0);
        expect(generator.fromScene).toHaveBeenCalledTimes(1);
        expect(generator.dispose).toHaveBeenCalledTimes(1); // 作り終えたら要らない
        expect(target.dispose).not.toHaveBeenCalled();
        remove();
        expect(scene.environment).toBeNull();
        expect(target.dispose).toHaveBeenCalledTimes(1);
    });
});
