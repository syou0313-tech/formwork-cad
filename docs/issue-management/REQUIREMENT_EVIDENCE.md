# 点検観点・承認範囲・検証証拠の対応

確認日: 2026-12-15（日本時間）。対象main: `f9ef8d1214b200913f0e7366885b322727b90b49`。現在の要求達成や性能合格を一括宣言する文書ではありません。
承認済みの要件は [完成の線](../COMPLETION_LINE.md) と後続の有効な判断で確認します。週次の点検観点を、新たな合否基準へ無断で昇格させません。

| 点検観点 | 今回確認した事実 | 未確認・次の確認 | 対応Issue |
|---|---|---|---|
| API応答3秒未満 | 図面読取には速さの条件を追加しない決定がある。同期APIと非同期処理は別。 | 対象API、計測区間、入力・負荷、集計方法、承認元。p95等を新設しない。 | [#21](https://github.com/syou0313-tech/formwork-cad/issues/21) |
| 同時100ユーザー | 通常CIの成功は100人の負荷実測ではない。 | 利用者数・接続数・同時操作数のどれか、対象環境と根拠。 | [#21](https://github.com/syou0313-tech/formwork-cad/issues/21) |
| PDF100MB・200ページ | 現行サイズ定数は300×1024×1024 bytes。PDF頁数経路は1頁以上を確認。 | 旧数値が容量上限か試験入力か、別経路を含む仕様との対応。実装上限だけで処理成功を保証しない。 | [#21](https://github.com/syou0313-tech/formwork-cad/issues/21) |
| ACL・組織/役割分離 | 現行CIは成功。対象となる役割/組織試験と実行結果の対応を維持する。 | 実環境の構成と確認範囲。現在の権限侵害を示す証拠は今回なし。 | [#21](https://github.com/syou0313-tech/formwork-cad/issues/21) |
| バックアップ・復元 | 隔離DB・原本復元の記録あり。現地復旧等には未確認が残る。 | スナップショット復元と運用復旧、現行版と過去の実演を分ける。 | [#17](https://github.com/syou0313-tech/formwork-cad/issues/17) |
| スリット | 第2版一覧に鉛直目地の長さを別行に出す範囲の記録あり。 | 入力・控除・集計・出力の対象範囲と受入。 | [#22](https://github.com/syou0313-tech/formwork-cad/issues/22) |
| 打込金物 | 専用テストと編集コンポーネントの所在を確認。 | 画面から保存・再読込・帳票までの受入証拠。存在だけで合格にしない。 | [#23](https://github.com/syou0313-tech/formwork-cad/issues/23) |

## 根拠

- [容量実装](https://github.com/syou0313-tech/formwork-cad/blob/f9ef8d1214b200913f0e7366885b322727b90b49/backend/src/services/drawing_service.py) / [PDF前処理](https://github.com/syou0313-tech/formwork-cad/blob/f9ef8d1214b200913f0e7366885b322727b90b49/backend/src/services/drawing_preprocess_service.py)
- [完成の線](https://github.com/syou0313-tech/formwork-cad/blob/f9ef8d1214b200913f0e7366885b322727b90b49/docs/COMPLETION_LINE.md) / [第2版一覧](https://github.com/syou0313-tech/formwork-cad/blob/f9ef8d1214b200913f0e7366885b322727b90b49/docs/SECOND_VERSION_LIST.md)
- [対象mainのCI成功](https://github.com/syou0313-tech/formwork-cad/actions/runs/49126317655) / [現行workflow](https://github.com/syou0313-tech/formwork-cad/blob/f9ef8d1214b200913f0e7366885b322727b90b49/.github/workflows/ci.yml)
- [条件4の証拠](https://github.com/syou0313-tech/formwork-cad/blob/f9ef8d1214b200913f0e7366885b322727b90b49/docs/verification/completion-condition-4/README.md)
- [打込金物のテスト](https://github.com/syou0313-tech/formwork-cad/blob/f9ef8d1214b200913f0e7366885b322727b90b49/backend/tests/test_embedded_hardware.py)
