"""初回の通しと同じ通信の代役に、頁ごとの保存応答を渡す。"""
import json
from pathlib import Path
import runpy

original = runpy.run_path("/first-run/standin/sitecustomize.py")
transport = original["_install"].__globals__
layouts = json.loads(Path("/standin/layouts.json").read_text(encoding="utf-8"))

def answer(body):
    if "アンカー基準方式" not in (body.get("system") or ""):
        return "unknown", {}
    # 一括取込は頁順に本読みする。呼出順は取込後に部材の元頁・階と突き合わせる。
    log = Path("/standin-log/requests.jsonl")
    previous = log.read_text().splitlines() if log.exists() else []
    index = sum(json.loads(line)["kind"].startswith("layout-") for line in previous)
    if index >= len(layouts):
        return "unknown", {}
    return f"layout-{index + 1}", layouts[index]


transport["_answer"] = answer
