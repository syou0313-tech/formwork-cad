/**
 * Fabric.js v6 独自部材クラス
 * 
 * このモジュールは、型枠積算CADシステムで使用する建築部材の独自クラスを提供します。
 * 
 * 設計思想:
 * - 幾何計算はPostGISが担当（バックエンド）
 * - フロントエンドのクラスは「データキャリア（情報の運び屋）」として機能
 * - Fabric.js v6のclassRegistryとcustomPropertiesを使用し、型安全なシリアライズ/デシリアライズを実現
 * - toObjectメソッドのオーバーライドを避け、型安全性を完全に維持
 * 
 * 利点:
 * 1. JSONシリアライズ時に型情報が保持される
 * 2. 部材ごとのUI制約がカプセル化される
 * 3. TypeScriptの型補完が完璧に機能する
 * 4. Fabric.js v6の厳格な型定義と完全に調和
 */

export { Column } from './Column';
export { Beam } from './Beam';
export { Wall } from './Wall';
export { Slab } from './Slab';
