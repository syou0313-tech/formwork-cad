/**
 * 3D 画面の光と色（表示だけ。数量の計算には使わない）。
 *
 * - 上の面・日の当たる横の面・当たらない横の面の明るさを分けて、角と奥行きを読めるようにする。
 * - 環境（室内の柔らかい光）で、光の当たらない面も真っ暗にしない。
 * - トーンマップは Neutral（凡例の色からなるべく動かさず、明るすぎる所だけを抑える）。
 */
import * as THREE from 'three';
import { RoomEnvironment } from 'three/examples/jsm/environments/RoomEnvironment.js';

/** 高精細の画面でも 2 倍まで（3 倍の画面で 9 倍の画素を塗らない） */
export const MAX_PIXEL_RATIO = 2;

// 明るさは実画面の画素で合わせた: 床の上の面が凡例の色とほぼ同じになる値（環境を強くすると色が白く薄まり、0 だと横の面が沈む）
const ENVIRONMENT_BLUR = 0.04;
const ENVIRONMENT_INTENSITY = 0.25;
const EXPOSURE = 1;

export function configureRenderer(renderer: THREE.WebGLRenderer, devicePixelRatio: number | undefined): void {
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.NeutralToneMapping;
    renderer.toneMappingExposure = EXPOSURE;
    renderer.setPixelRatio(Math.min(devicePixelRatio || 1, MAX_PIXEL_RATIO));
}

export function addLights(scene: THREE.Scene): void {
    // 下からの色は明るめの灰: 床と梁の底の面（型枠を見る面）を沈ませない
    scene.add(new THREE.HemisphereLight(0xffffff, 0xcfd2d8, 0.6));

    // 主の光は斜めから。x と z を同じにすると、隣り合う横の面が同じ明るさになって角が消える
    const sun = new THREE.DirectionalLight(0xffffff, 2);
    sun.position.set(7, 20, 14);
    scene.add(sun);

    // 反対側の弱い補助光（影の側の 2 面にも差を付ける）
    const fill = new THREE.DirectionalLight(0xffffff, 0.6);
    fill.position.set(-14, 8, -6);
    scene.add(fill);
}

/** 環境の光を作って貼る。返り値は片付け */
export function applyEnvironment(generator: THREE.PMREMGenerator, scene: THREE.Scene): () => void {
    const room = new RoomEnvironment();
    const target = generator.fromScene(room, ENVIRONMENT_BLUR);
    room.dispose();
    generator.dispose();
    scene.environment = target.texture;
    scene.environmentIntensity = ENVIRONMENT_INTENSITY;
    return () => {
        scene.environment = null;
        target.dispose();
    };
}
