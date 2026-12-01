# 断面表の見落としと欄の混同の検証

完成の条件 1。受付した図面の表を、役目の判断から断面の照合まで根拠つきで渡せるようにするための下調べ。実図面の調査は作業枝 `f48d75e8` の保存済み記録に対し、同じ原図の文字と位置を照合した。記録番号と図番つきの集計は担当報告 `T-V2-PRE5.md` に置く。

試験は [架空の断面表](../../../backend/tests/test_harness_v2_pre5_section_sources.py) を使う。下調べ時の失敗予定を、実装の前に外して 8 件の失敗を確かめた。確認前の頁や部分図は根拠と問いを残し、断面を確定しない。閉じた罫線と見出しの確認は別に扱う。階別に並ぶ断面と、同じ階の端部・中央は元の升目で照合する。明示された同じ欄に本当に異なる値がある場合は、人への問いと両方の根拠を残す。通り芯は丸に付いた文字と位置で識別する。実測は [実装後の検証](../harness-v2-flow2b/README.md) に記録する。

```bash
bash ~/.claude/autorun/heavy-yield.sh env \
  PYTHONDONTWRITEBYTECODE=1 \
  PYTHONPATH=/tmp/formwork-t-v2-p3-test:backend \
  DATABASE_URL=postgresql+asyncpg://test:test@127.0.0.1:1/formwork_test \
  python3 -m pytest -p no:cacheprovider backend/tests/test_harness_v2_*.py -q
```
