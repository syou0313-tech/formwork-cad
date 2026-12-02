# 計算と帳票の段

完成条件1、設計書 v2.66。正解との差と自動で指摘できた不足面積は未測定。

- 11-1 は採用した形・階相対の高さ・接続相手の記録を照合し、積算の入口で実寸ミリメートルをメートルに直す。使った基準、元の記録番号、製品の計算式と数量を保存する。未確認の接続は保留する。
- 11-1b は前段を含む手拾いの場所、手、試した三つの道、問いと答えを検査する。証明が欠けた場合は番号と不足欄を残し、帳票の発行を保留する。
- 11-2 と 11-3 は同じ数量から社内向けと提出用の Excel・確認用 PDF を作る。仮は表紙と各頁に表示する。社内向けでは明細から図番と根拠に戻り、手拾い、仮、質問と答え、参考、段別の門を確認できる。保留した図に頼る部材は明細から除き、社内向けの付録に残す。
- 11-2b は区分別の数と検算、門を画像なしで Q12 に渡す。指摘した差は独立した数値資料で照合し、再測定する段と記録を保存する。確かめられない指摘は人への問いにする。
- 11-門 は部材別の比較可能件数、手拾いの証明、帳票の合計の三条件を別々に数える。仮の数の不足と、引き渡した数量・証明の食い違いを区別する。

## 二棟の保存記録から再実行

原本の指紋が全段で一致する保存記録を使う。通常の入口は各段の保存をそろえて `--stage S11` で動かす。保存版の検証には次の命令を棟ごとに分けて使う。先行の帳票は、記録の版が古くなった時または門で止まった時に履歴へ移す。

```bash
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/tmp/formwork-t-v2-p3-test:backend
export DATABASE_URL=postgresql+asyncpg://test:test@127.0.0.1:1/formwork_test
bash ~/.claude/autorun/heavy-yield.sh python3 docs/verification/harness-v2-c10/run_c10.py "$building" \
  --input "$upstream" --height "$height" --matching "$matching" --checks "$checks" \
  --output "$questions" --for-s11
bash ~/.claude/autorun/heavy-yield.sh python3 docs/verification/harness-v2-c11/run_c11.py "$building" \
  --input "$upstream" --height "$height" --matching "$matching" --checks "$checks" \
  --questions "$questions" --output "$out"
```

検証命令は数量の記録・版、代役への照会、門の分子と分母を照合する。帳票の発行時は Excel の明細と合計を読み戻し、確認用 PDF の頁数と仮の印を確かめる。人工知能の実照会と公開環境での画面利用は未測定。
