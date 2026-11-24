#!/usr/bin/env python3
"""段 0 の 5: 取り込んだままの案件の物差し（値の出どころ・無言の 0・問いの数・見張り）を件数だけで出す。

  gauges.py <collect_state.py の場所> …      値の出どころは製品の部品（/value-sources）の答えを数え直す
「出どころなし」は、値が 0（入っていない）と、0 でない値（＝印の無い既定か、出どころを残さなかった読み）を分ける。
天端は pos_z と高さから計算した値なので、階の床と同じ 0 でも「無言の 0」かもしれない。level_source が unresolved の物だけを無言の 0 に数える。
"""
import collections
import json
from pathlib import Path
import sys

for place in map(Path, sys.argv[1:]):
    load = lambda n: json.loads((place / f"{n}.json").read_text())["payload"]  # noqa: E731
    values, questions, watch = load("value-sources"), load("questions"), load("watch")
    trial = json.loads(next(place.glob("trial-p*.json")).read_text())
    ai = {m["id"]: m for ms in trial["members"].values() for m in ms}
    out = collections.defaultdict(collections.Counter)
    for m in values["members"]:
        for field, s in m["sources"].items():
            kind = s["kind"]
            if kind == "none":
                kind = "none_empty" if not s["value_m"] else "none_with_value"
            out[kind][field] += 1
    unresolved = [m for m in ai.values() if (m.get("ai_extracted") or {}).get("level_source") == "unresolved"]
    summary = {"place": place.name, "seconds": trial["elapsed_seconds"], "members": len(ai),
               "by_type": dict(collections.Counter(m["type"] for m in ai.values())),
               "sources": {k: dict(v) for k, v in sorted(out.items())},
               "level_unresolved": len(unresolved), "level_unresolved_saved_as_0": sum(m["pos_z"] == 0 for m in unresolved),
               "height_missing": sum(not m.get("height") for m in ai.values()),
               "members_weak": next((g["members"] for g in values["summary"]["groups"] if g["group"] == "weak"), None),
               "questions": questions["summary"], "stages": {s["stage"]: [s["open"], s["total"]] for s in questions["stages"]},
               "watch_open": sum(1 for s in watch["suspicions"] if not s.get("answer")), "watch_all": len(watch["suspicions"]),
               "watch_failed": len(watch.get("failed_watches") or [])}
    print(json.dumps(summary, ensure_ascii=False))
