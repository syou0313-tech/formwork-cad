# 支えの種類を尋ねる画像の測定

棟 A の原図を第 0 段から第 5 段まで流す。第 5 段では通常の入口が代役に実際に渡した PNG を開く。候補の紙座標を画像座標に移し、対象の外側に重ねた赤い枠の上下左右に、幅 3 画素の赤が端から端まで続くかを数える。問いと一緒に送る文字から、候補の実寸と部材リストの 2 欄を読み戻す。画像や図面の文字は測定結果に保存しない。

原図のパスを `pdf`、新しい非公開の出力先を `out` とする。実行前に `df -h /mnt/c` で 30GB 以上の空きを確かめる。以下の例は作業ツリー直下から実行する。

```bash
set -e
export PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH=/tmp/formwork-t-v2-p3-test:backend
export DATABASE_URL=postgresql+asyncpg://test:test@127.0.0.1:1/formwork_test
answers=docs/verification/harness-v2-e2e/answers/A.json
for stage in S0 S1 S2 S3 S4; do
  bash ~/.claude/autorun/heavy-yield.sh python3 docs/verification/harness-v2-e2e/run_all.py \
    "$pdf" - "$out" --stage "$stage" --answers "$answers" --mock normal
done
bash ~/.claude/autorun/heavy-yield.sh python3 docs/verification/harness-v2-q8show/measure_images.py \
  "$pdf" "$out" "$answers" "$out/画像の測定.json"
```

2026-12-04 の棟 A では、第 0〜5 段が各終了値 0。支えの候補 66 件のうち、交点が一つに決まった 60 件で代役に照会した。60 枚の長い辺はすべて 1,000 画素で、候補位置の赤い枠と添付する寸法の 3 欄を 60 件とも確認した。送信前の保留は 0 件、段に保存した応答は 60 件、種類を照合して採用できた支えは 0 件。梁の両端の支えが確定した割合は 0／24 本で、第 5 段の門は「仮で進める」。実際の AI の判定精度は未測定。[測定結果と保留の内訳](2026-12-04-building-a.json)
