"""最下階の柱・基礎柱（v19）を、公開中の dev スタックへ反映する（数量が変わる・形の計算の版が上がる・画面も入れ替える）。

前回の反映の道具 ../2026-11-13-slab-legend/deploy_slab_legend.py（中身は ../completion-condition-1/deploy_contact_fixes.py と、
見張りの版・入口・全部の案件の見張りの確かめ）をそのまま使い、次の 1 つだけを変える（2026-11-14）:
- 全部の案件の再計算の比べで「変わってよい列」に、コンクリートの体積（concrete_volume）を足す。最下階の柱を基礎梁上面から、
  基礎柱を基礎梁の下端（独立基礎があれば上面）まで立てるので、柱のコンクリートが増え、柱が貫く基礎梁のコンクリートが減る
  （柱が先・基礎梁は柱の面から面まで）。今までの反映は型枠の値だけが変わる直しだったので、道具はそれ以外の列の変化で止めていた。
  固定・底面の扱い・部材の欠けは今までどおり止める。

退避・前提の確かめ・止める順（API → 処理担当）・早送り・起こす順（処理担当 → API）・画面の入れ替え・戻し方は前回と同じ。
DB の移行は無い（起点 bb06742 から backend/alembic は変わらない）。

承認: 反映の計画（plan mode で翔さんが承認・壁打ちの照合の後）。承認の前は --backup も --check も流さない。

  python3 deploy_lowest_column.py --backup --private /home/syou/backups/formwork-cad/lowest-column-deploy
  python3 deploy_lowest_column.py --check  <共通の引数>
  python3 deploy_lowest_column.py --apply  <共通の引数>

共通の引数（値は反映の計画に書く。比べに使った退避が反映の直前と違う時は、直前の退避で全部の案件の比べをやり直す）:
  --base bb06742 --branch feat/lowest-column --private /home/syou/backups/formwork-cad/lowest-column-deploy \
  --regression ../2026-11-14-lowest-column/live-regress-result.json --regression-dump <比べに使った退避> --expect-changed <数> \
  --expect-algorithm geometry-v19-lowest-column --expect-contact-gap 0.002 \
  --old-frontend-tag <今の画面のタグ> --old-frontend-id <その ID> \
  --frontend-image <実画面で確かめたイメージ ID> --frontend-commit <そのイメージを作った commit> \
  --full-label <全体試験のラベル> --label lowestcolumn --plan "<承認の文>"
"""
import importlib.util
from pathlib import Path

HERE = Path(__file__).resolve().parent
SLAB_LEGEND_TOOL = HERE.parent / "2026-11-13-slab-legend" / "deploy_slab_legend.py"
spec = importlib.util.spec_from_file_location("deploy_slab_legend", SLAB_LEGEND_TOOL)
assert spec and spec.loader, SLAB_LEGEND_TOOL
S = importlib.util.module_from_spec(spec)
spec.loader.exec_module(S)
D = S.D   # deploy_contact_fixes（deploy_slab_legend が見張りの確かめを差し込んだもの）

# 変わってよい列: 型枠の値（今まで）＋コンクリートの体積（最下階の柱・基礎柱と、柱が貫く基礎梁）
assert {"adopted", "formwork_area", "formwork_area_sfcgal"} <= D.FORMWORK_FIELDS, D.FORMWORK_FIELDS
D.FORMWORK_FIELDS = set(D.FORMWORK_FIELDS) | {"concrete_volume"}

if __name__ == "__main__":
    D.main()
