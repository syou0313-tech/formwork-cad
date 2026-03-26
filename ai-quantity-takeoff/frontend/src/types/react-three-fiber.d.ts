/**
 * React Three Fiber型拡張
 * Three.jsのJSX要素をReactで使用できるようにする
 */

import { extend } from '@react-three/fiber';
import * as THREE from 'three';

// Three.jsのすべてのオブジェクトをReact Three Fiberに登録
extend(THREE);

// TypeScript型定義の拡張
declare global {
    namespace JSX {
        interface IntrinsicElements {
            group: any;
            mesh: any;
            boxGeometry: any;
            meshStandardMaterial: any;
            lineSegments: any;
            edgesGeometry: any;
            lineBasicMaterial: any;
            extrudeGeometry: any;
            shapeGeometry: any;
            ambientLight: any;
            directionalLight: any;
            pointLight: any;
        }
    }
}

export { };
