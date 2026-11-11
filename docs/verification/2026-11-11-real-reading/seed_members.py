#!/usr/bin/env python3
"""保存済みの実際の読取の結果（read_trial.py の出力）の部材を、隔離環境の案件の階へ入れ直す（2026-11-12・確認 C）。

  FWQO_STATE_DIR=<live_stack の状態> FWRR_PRIVATE_DIR=<試用データの置き場> python3 seed_members.py <読取の結果 JSON> [--floor 1F]

なぜ: 確認 C（従来の読み方で AI が読めなかった項目の扱い）は、読取の後の判定だけを変える。取込そのものは変えていない。
同じ図面を実際の AI で読み直したところ、AI の応答が出力の上限（65,536 トークン）で切れて取込が失敗した
（11-12 01:42〜01:52・約 3.9 米ドル）。追加の費用をかけずに、11-11 14:30 に実際の AI で読んだ同じ図面の結果
（今の公開の版で「69 部材すべてが数量を止め、登録が要る項目 469」と数えたもの）を、そのまま隔離環境へ入れて確かめる。

入れ方: 隔離環境の API のコンテナの中で、製品のモデル（src.db.models.Member）を使って行を作る（取込の処理は通さない）。
AI の読取の記録（ai_extracted）・寸法・位置・形・印は保存済みの値のまま。変えるのは、行の ID・階・図面（この隔離環境に
同じ PDF を入れたもの）だけ。確認済みの印・人の入力は入れない（保存済みの値にも無い）。数量は入れない（積算で作る）。

相手は FWQO_STATE_DIR の隔離環境だけ（名前が fwrr-stack- で始まるコンテナ）。公開中のスタックには触れない。
顧客の図面と読取の結果は repo に置かない（引数の JSON は非公開の場所のもの）。
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from read_trial import STATE_DIR, load_state  # noqa: E402

KEYS = ("type", "name", "width", "depth", "height", "pos_x", "pos_y", "pos_z", "offset_x", "offset_y", "offset_z",
        "relative_x", "relative_y", "formwork_type", "location_type", "bottom_face_policy", "properties",
        "ai_extracted", "needs_review", "review_reason", "confidence_score", "source_bbox", "rebar_size",
        "pickup_order", "is_anchor")

CODE = r'''
import asyncio, json, sys
from uuid import UUID, uuid4
from geoalchemy2.elements import WKTElement
from sqlalchemy import select, func
from src.db.session import async_session_maker
from src.db.models import Floor, Member

async def main(payload):
    floor_id, drawing_id = UUID(payload["floor_id"]), UUID(payload["drawing_id"])
    async with async_session_maker() as db:
        floor = (await db.execute(select(Floor).where(Floor.id == floor_id))).scalar_one()
        existing = (await db.execute(select(func.count()).select_from(Member).where(Member.floor_id == floor_id))).scalar()
        assert existing == 0, f"the floor already has {existing} members"
        for row in payload["members"]:
            values = {key: row.get(key) for key in payload["keys"] if key in row}
            member = Member(id=uuid4(), floor_id=floor.id, is_confirmed=False, is_locked=False, is_deleted=False,
                            grid_id_x=None, grid_id_y=None, source_drawing_id=drawing_id, source_page=1, **values)
            if row.get("geometry"):
                member.geometry = WKTElement(row["geometry"], srid=0)
            db.add(member)
        await db.commit()
        count = (await db.execute(select(func.count()).select_from(Member).where(Member.floor_id == floor_id))).scalar()
    print(json.dumps({"inserted": count}))

asyncio.run(main(json.loads(sys.stdin.readline())))
'''


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("result")
    parser.add_argument("--floor", default="1F")
    args = parser.parse_args()
    state = load_state()
    stack = json.loads((STATE_DIR / "state.json").read_text())
    api = stack["names"]["api"]
    assert api.startswith("fwrr-stack-") and api.endswith("-api"), api
    data = json.loads(Path(args.result).read_text())
    rows = data["members"][args.floor] if isinstance(data["members"], dict) else data["members"]
    payload = {"floor_id": state["floors"][args.floor], "drawing_id": state["drawing_id"], "keys": list(KEYS),
               "members": rows}
    # コンテナは読み取り専用なので、処理は引数で、部材は標準入力で渡す
    run = subprocess.run(["docker", "exec", "-i", "-w", "/app", api, "python", "-c", CODE],
                         input=json.dumps(payload, ensure_ascii=False) + "\n", capture_output=True, text=True)
    if run.returncode:
        sys.exit(run.stderr[-2000:])
    print(run.stdout.strip().splitlines()[-1])


if __name__ == "__main__":
    main()
