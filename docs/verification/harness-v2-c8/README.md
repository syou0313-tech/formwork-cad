# 突き合わせの段を保存記録から流す

受付から部材の形までの保存先は `/tmp/formwork-flow3`、高さの保存先は `/tmp/formwork-c7`。監査後の再実行は一棟ずつ行い、`/tmp/formwork-c8f/<棟>/` に `S8.json` と `S8-測定.json` を保存する。

```bash
bash ~/.claude/autorun/heavy-yield.sh env \
  PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/tmp/formwork-t-v2-p3-test:backend \
  python3 docs/verification/harness-v2-c8/run_c8.py A --output /tmp/formwork-c8f
bash ~/.claude/autorun/heavy-yield.sh env \
  PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/tmp/formwork-t-v2-p3-test:backend \
  python3 docs/verification/harness-v2-c8/run_c8.py B --output /tmp/formwork-c8f
```

- 受付から高さまで同じ原本の指紋を確認する。審査の代役に、前の段の保存済みの結果表・検算・門の数と、この段の照合の表を渡す。参考の見直しの指示文は設計書の `caution.json` から読む。
- `決まった照合` は手ごとの判定記録を数える。参考と審査を含む。`突き合わせが済んだ部材` は、元の部材番号から支え・形・高さを結んだ別の分母で数える。台帳の未接続と確認済みの対象ゼロは門で区別する。
- `黙って落ちる物` は、元の台帳から照合の記録や開いた問いへ結べなかった件数。線の対の探索保留は図と原線番号で候補ごとに数え、相手の番号が不明な記録も問いに残す。
- `根拠の索引` は出力の依存を受付までたどる。元の値は前段の保存ファイルで引き、同じ原本の指紋と番号を使って照合する。見つからない番号は参照元とともに索引と測定に残す。
- `境の部材の有効な工区の割当` は既定側への差し替え後の境の割当。既定の側を拾わない設定なら有効0件になる。既定が決まらない部材は確認待ちの割当に残す。
- `人の答えで差し替えた記録` と参考の `戻す手` には、依存をたどって流し直す記録番号がある。9-3 の記録は、入口の `reread_result` に渡すと柱を再照合する。受け付けた回答と再読前の状態を記録に残す。前段への掛け直しと帳票での表示は製品の通しで接続する。

合成記録と読取ハーネス第2版の回帰試験は以下の命令で流す。

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/tmp/formwork-t-v2-p3-test:backend \
  DATABASE_URL=postgresql+asyncpg://test:test@127.0.0.1:1/formwork_test \
  python3 -m pytest -p no:cacheprovider backend/tests/test_harness_v2_*.py -q
```
