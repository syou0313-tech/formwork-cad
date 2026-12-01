# 高さの段の保存記録による検証

先回り時点の保存記録による検証。通常入口を原図につないだ測定と、現在の確かめ方は [高さの段の検証](../harness-v2-s7/README.md) に記載した。

完成の条件1のうち、高さの記録、数えられない理由、人への問い、出口の門を確かめる。入力は `/tmp/formwork-flow3` に保存された土台・リスト・符号・支え・部材の形の各段の記録。五つの記録の原本の指紋を照合する。審査には数字の表を渡し、答える相手は代役とする。

## 流し方

リポジトリ直下から一棟ずつ実行する。

```bash
bash ~/.claude/autorun/heavy-yield.sh env \
  PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/tmp/formwork-t-v2-p3-test:backend \
  python3 docs/verification/harness-v2-c7/run_c7.py A

bash ~/.claude/autorun/heavy-yield.sh env \
  PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/tmp/formwork-t-v2-p3-test:backend \
  python3 docs/verification/harness-v2-c7/run_c7.py B
```

出力先は `/tmp/formwork-c7/A` と `/tmp/formwork-c7/B`。各棟の `S7.json` に高さの記録、確認項目、審査の記録、社内帳票に渡す段別測定が入る。`S7-測定.json` には部材の確定数、未確定の理由、不足した欄、問いを束ねる前後の件数、質問ごとの条件評価・呼び出し・代役到達数が入る。

部材数は保存済みの梁、柱、床区画、種類が未確認の支えを数える。リストとのせいの照合は梁、二重拾いの照合は数えられる床の共有辺が分母。共有辺の台帳が不足する区画は別に数え、出口に理由を残す。高さと照らす元の記録の番号は `頼った値` と `値.部材` に入る。数値は実寸 mm。絶対高は1階の床の高さを原点にする。

## 合成記録による試験

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/tmp/formwork-t-v2-p3-test:backend \
  DATABASE_URL=postgresql+asyncpg://test:test@127.0.0.1:1/formwork_test \
  python3 -m pytest -p no:cacheprovider backend/tests/test_harness_v2_c7_*.py -q
```

高さの基準が不明な時、断面の答えが合わない時、柱の上の梁が一つに決まらない時、床の仕上げとコンクリートを区別する時、床の辺の両側を確かめる時、審査で数を照合する時の記録を確かめる。合成した切り出しを使う試験では、代役の答えと元の質問の記録まで通す。

## 監査の再現

`backend/tests/test_harness_v2_c7_stage.py` の `test_audit_` で、監査の指摘に対応する例を流す。床の数値回答は、束ねた問いの中の各項目番号を鍵にし、`対象`、`単位` に `mm`、要求された寸法欄を渡す。差し替え元の値と時刻は結果の `差し替え` に残る。同じ回答の記録を `prior_records` に渡した再実行では記録済みの時刻を使う。

入口へ渡す高さ資料は同じ棟・階の部材番号または区画番号で照合する。床の段差を読む時は、両区画別の紙面位置と高さの種類を切り出しの資料に添える。既存の質問台帳に床段差の指示文を登録するまで、`question_port` は床段差の画像照会を保留する。保存記録の再現には原図画像が含まれず、原図から資料を抽出する処理と読取の精度は未測定。
