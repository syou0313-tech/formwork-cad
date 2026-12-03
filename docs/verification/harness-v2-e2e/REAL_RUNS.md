# 実際の AI に送る場合の入力と費用

どちらも送信を認められた原図、案件用の Anthropic 設定とバックエンドの依存を使う。費用上限は米ドル。以下の命令は準備用で、今回の検証では送信していない。

## 柱 1 本

受付が保存した圧縮ファイルと同じ場所の `records.jsonl`、頁の仕分けが保存した `pages.json` と `records.jsonl`、受付時と同じ原図 PDF、柱について確認した入力 JSON、新しい出力先を指定する。別紙がある場合は `--supplement 通し番号 PDF 頁` を加える。柱の線、梁、四側面、高さの確認入力は[柱の入力欄](../harness-v2-thin-real/README.md)に従う。

```bash
PYTHONPATH=/tmp/formwork-t-v2-p3-test:backend python3 docs/verification/harness-v2-thin-real/run_column.py \
  --real --intake "$THIN_INTAKE" --roles "$THIN_ROLES" --scenario "$THIN_CONFIRMED" \
  --pdf "$THIN_PDF" --out "$THIN_OUT" --cap "${V2_CAP_USD:?承認済みの上限を指定}" --output-tokens 4096
```

以前の柱の代役の記録では、選んだ原図と補足資料で帳票まで 20 回。次表は同じ経路を仮定し、1 回を入力 5,000・出力 400 トークンで見積もったもの。製品の単価表の `claude-sonnet-5-5`（100 万トークン当たり入力 2・出力 10 米ドル）を使う。

| 問いの型 | 回数 | 見込み米ドル |
| --- | ---: | ---: |
| Q2、Q3、Q8、Q9、Q10、Q16 | 各 1 | 各 0.014 |
| Q5 | 2 | 0.028 |
| Q12 | 12 | 0.168 |
| Q4、Q6、Q7、Q11、Q13、Q14、Q15 | 各 0 | 各 0 |
| 合計 | 20 | 0.280 |

確認した入力が欠けると質問を残して明細を保留する。実際の原図、回答の再送・読み直しによって回数と費用は変わる。指定する上限は見込みと別に、送信前の最大費用の予約に使う。

## 1 棟

原図 PDF と、その棟専用の新しい出力先を用意する。持っている人の回答は問い番号から回答への辞書にして `--answers "$V2_HUMAN_ANSWERS"` で追加できる。代役の AI の回答を含む開発用ファイルは実送信の入力に使わない。第 2 引数の `-` で原図の受付から始め、門が許す段まで 1 棟・1 段ずつ進む。

```bash
PYTHONHASHSEED=0 PYTHONPATH=/tmp/formwork-t-v2-p3-test:backend python3 docs/verification/harness-v2-e2e/run_all.py \
  "$V2_PDF" - "$V2_LIVE_OUT" --live --cap-usd "${V2_CAP_USD:?承認済みの上限を指定}" \
  --model claude-sonnet-5-5 --output-tokens 1024
```

型別の回数と見込みは、その棟を代役で新しい出力先に一度通した集計から読む。次の命令は原図を開かず、送信もしない。

```bash
python3 docs/verification/harness-v2-e2e/estimate_real.py "$V2_MOCK_SUMMARY"
```

`V2_MOCK_SUMMARY` は「段ごとの測定」を持つその回の通し結果 JSON。回数は画像を伴う依頼、文字だけの審査、再試行を含む。費用は各試行の指示文字のバイト数、画像の画素数、出力上限から作った段の見込みを型ごとに合計する。到達していない段は未測定として出す。実際の回答で分岐が変わった場合の回数と実額は未測定。実送信では同じ出力先の費用台帳と予約を段をまたいで使う。
