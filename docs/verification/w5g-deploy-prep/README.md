# 読取のハーネスの段 2 の D（W5 の (5) の残り・断面の読みを人に見せる）の反映の 1 枚（2026-11-28・第 150 回・完成の条件 1・2）

**状態: 全体試験が緑・予行が合格（第 150 回に反映）。**

## 反映する物

- 枝 `feat/wall-bands` のこの README を含む commit。製品のコードは `405eaf9`。公開中は `ec2dcda`（2026-11-28 21:01・製品のコードは `7116d8d`）。早送りで統合できる。
- 見張り「伏図の頁の断面の図」（`watches/plan_sections.py`・`watches/service.py`）が、取込の残した断面の読み（案件の設定 `section_readings`・第 149 回）を読む。その頁の読みがあれば:
  - 根拠の文の「ソフトは頁の中の断面の図を読んでいません」を「断面の図 n つのうち m つを通りごとに読みました: 候補 a・確かめが要る形 b・外した形 c。候補は確定前の読みで、数量には入れていません」に替える（読めなかった頁は理由を出す）。
  - 内訳（画面の質問の下の箇条）に「候補（確定前）: A-A断面の通り X1 に腰壁 高さ 1000・厚さ 150mm」「確かめが要る形: B-B断面の通り X2・種類を決められない（推奨 高さ 400・厚さ 120mm）」を 12 行まで（超えた分は数）。
  - 線で裏付けた候補がある時だけ、推奨の答えを「描かれている（長さと高さを入れて壁を作る）」にする。
- 文の部品は `reading/sections.py` の `find_reading`・`reading_lines`（AI を使わない純関数）。
- **部材・数量の列は変えない。指紋も変えない**（答えた問いは読み直しで開き直さない）。壁ができるのは、今までどおり人が長さ・高さ・厚さを答えた時だけ。
- DB の移行 0・依存 0・compose の定義 0・scripts 0・画面 0（質問の内訳と推奨は今の画面がそのまま出す）。

## 顧客に見える所

- 第 149 回の後に新しく PDF の伏図を取り込み、断面の図が読まれ、その頁の階と 1 つ上の階に壁が 0 枚の案件だけ、見張りの質問の文と内訳と推奨の印が変わる。今の公開環境の 15 案件には `section_readings` がまだ無い（第 149 回の後の取込が無い限り）ので、表示は変わらない。

## 止まる時間・戻し方

- API の停止は前回と同じ形（前回 31.6 秒）。画面は入れ替えない。
- 戻し方: コードを `ec2dcda` に戻す（道具の戻しの手順）。DB の移行が無いので DB はそのまま。

## 手順

```
python3 docs/verification/c7-deploy-prep/c7_deploy.py --backup --plan docs/verification/w5g-deploy-prep/deploy-plan.json --target <反映する commit の hash>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --apply  --plan docs/verification/w5g-deploy-prep/deploy-plan.json --target <反映する commit の hash>
```

## 合格の線（ハーネスの計画 第 2 節）の 2 案件の数字

- 変わらない（読みの記録を見せるだけ）。読み（実際の AI）の正しさ・黙った見落としの数・人の答えを入れない率・入れた率・区分ごとの比・印の付かない差は**未測定**（実際の AI を使っていない。イエローハットの測りは問 C-020）。
- 答えの棚: 棚の写しはどれも第 149 回より前の取込で `section_readings` を持たないので、見張りの出力は前と同じ（読みの無い頁は文も推奨も変わらないことを `test_a_reading_of_another_drawing_or_page_is_not_used` で確かめた）。速い流し方は第 148・149 回の読取の変更（`reading/sections.py`・`figure_reading.py` は `FAST_SAFE` の外）で使えず、流していない。

## 証拠

| 確かめ | 結果 |
|---|---|
| 対象の試験（隔離・DB つき・`w5gfiles2`・7 ファイル） | 59 passed・18 xfailed（S12 の未実装の段）・終了値 0 |
| 全体試験（隔離・2 組・`w5gfull`・`405eaf9`・基準 7,073 件＝公開中の版の 7,066 件に `test_watch_plan_sections.py`・`test_watch_section_walls_fix.py` を足し替えた物） | **7,052 passed・2 skipped・19 xfailed・終了値 0・名前と判定が基準と一致**（2,729 秒・`~/reports/autorun/formwork-cad/predeploy-backend-w5g/full1/`） |
| 予行（`ec2dcda` → `cb2122d` → 戻し・反映の前の退避 `pre-deploy-20261128-220150.sql.gz`・15 案件 3,333 部材・`rehearsal-result.json`） | **8 項目すべて合格**（移行が走らない・起動と帳票で表が変わらない・帳票 200・処理担当の応答・帳票の数量が変わらない・戻すと同じ・往復の再計算） |
