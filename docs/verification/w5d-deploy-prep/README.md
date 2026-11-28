# 読取のハーネスの段 2 の D の前半（W5 の (4)・読取の指示と知識を 1 か所に）の反映の 1 枚（2026-11-28・第 147 回・完成の条件 1・2）

**状態: 全体試験が緑・予行を流す前（結果は下の「証拠」に書き足す）。**

## 反映する物

- 枝 `feat/wall-bands` のこの README を含む commit。製品のコードは `d858e8f`。公開中は `47ec694`（2026-11-28 18:31・製品のコードは `266229c`）。早送りで統合できる。
- 新しい部品 `backend/src/services/reading/knowledge.py`: 読取の共通の指示 5 つ・積算の決まり（区分の順序・面積によらず引く 4 組・1.0㎡・0.5㎡。計算の正本 `calculation_constants` から作る）・描き方の知識 32 件（一覧の番号つき・一般の書き方に直した文）。版 `reading-knowledge-1` と中身の指紋を持つ。
- 伏図を読む 6 つの要求（1 枚の画像で読む・分割読取の全体と部分・符号の一覧を使う読取の配置・符号・区画）が、同じ知識の文を指示の末尾に足す（`ai_vision_service.py`）。頁の仕分けと符号表の読取は変えない。
- 取込が、実際に送った版と指紋を部材の読取の記録（`ai_extracted.reading_observation.knowledge`）に残す（代役の読取は None）。
- 描き方の知識の一覧（`drawing_conventions.py`）に 56 を足した（第 146 回に文書にだけ足し、一覧の試験が落ちていた）。
- DB の移行 0・依存 0・compose の定義 0・scripts 0・画面 0。数量の計算は変えない。

## 顧客に見える所

- 画面は変わらない。**新しく図面を取り込む時（実際の AI で読む時）だけ**、AI への指示が 1 要求あたり約 2,800 字長くなる。読みの中身が変わり得る（描き方の知識が AI に届くのは今回が初めて）。実際の AI での測りはこの回ではしていない（板の決まりで実際の AI を使わない）。
- 費用: 指示が長い分、1 頁の AI の費用が増える（実額は未測定）。費用の上限（1 要求 12・1 頁 25・1 回の取込 70・1 日 100 米ドル）は変えない。
- 公開環境の既存の部材・数量・帳票は変わらない（取り込み済みの部材は読み直さない）。

## 止まる時間・戻し方

- API の停止は前回と同じ形（前回 29.9 秒）。画面は入れ替えない。
- 戻し方: コードを `47ec694` に戻す（道具の戻しの手順）。DB の移行が無いので、DB はそのまま。記録に残った `knowledge` の鍵は前の版のコードは読まない（害は無い）。

## 手順

```
python3 docs/verification/c7-deploy-prep/c7_deploy.py --backup --plan docs/verification/w5d-deploy-prep/deploy-plan.json --target <反映する commit の hash>
python3 docs/verification/c7-deploy-prep/c7_deploy.py --apply  --plan docs/verification/w5d-deploy-prep/deploy-plan.json --target <反映する commit の hash>
```

## 合格の線（ハーネスの計画 第 2 節）の 2 案件の数字

- この回は読み直していない（実際の AI を使わない）ので、2 案件の「行き先の無い頁」「図」の数は第 146 回のまま（イエローハット 1 頁中 0・岐阜 71 頁中 47／図 7 と 715）。根拠の弱い数量・人の答えを入れない率・入れた率・質問の数も変わらない（未測定）。
- 新しく測れる物: 今後の取込の部材に、読んだ知識の版が残る（公開環境の既存の部材は版なし＝知識を送る前の読み）。

## 証拠

| 確かめ | 結果 |
|---|---|
| 対象の試験（隔離・DB つき・`w5dfiles3`・29 ファイル） | 803 passed・22 xfailed（S12 の未実装の段）・終了値 0 |
| 全体試験（隔離・2 組・`w5dfull`・`d858e8f`・基準 7,027 件＝前の 7,020 件に `test_reading_knowledge.py` と `test_w5_reading_acceptance.py` を足し替えた物） | **7,002 passed・2 skipped・23 xfailed・終了値 0・名前と判定が基準と一致**（2,543 秒・`~/reports/autorun/formwork-cad/predeploy-backend-w5d/full1/`） |
