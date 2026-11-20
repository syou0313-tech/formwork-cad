"""前後の壁の帯の結果（run_pages.py の出力）を頁ごとに比べる（JSON だけ・製品のコードを使わない）"""
import json, sys
from collections import Counter, defaultdict
before, after = (json.load(open(p))["pages"] for p in sys.argv[1:3])
def key(b): return (b["orient"], tuple(b["box"]))
def m(x): return round(x / 1000, 2)
summary = {}
for page in sorted(set(before) | set(after), key=int):
    B, A = before.get(page, {}), after.get(page, {})
    bb = {key(b): b for b in B.get("bands", [])}; ab = {key(b): b for b in A.get("bands", [])}
    changed = defaultdict(lambda: [0, 0]); undecided = defaultdict(lambda: [0, 0])
    for k in set(bb) & set(ab):
        tb, ta = bb[k]["thickness_mm"], ab[k]["thickness_mm"]
        if ab[k].get("thickness_choices"):
            c = tuple(ab[k]["thickness_choices"]); undecided[(tb, c)][0] += 1; undecided[(tb, c)][1] += ab[k]["length_mm"]
        elif tb != ta:
            changed[(tb, ta)][0] += 1; changed[(tb, ta)][1] += ab[k]["length_mm"]
    lost = [bb[k] for k in set(bb) - set(ab)]; gained = [ab[k] for k in set(ab) - set(bb)]
    exb = {r: (v["count"], v["length_mm"]) for r, v in (B.get("excluded") or {}).items()}
    exa = {r: (v["count"], v["length_mm"]) for r, v in (A.get("excluded") or {}).items()}
    ow = (A.get("excluded") or {}).get("outside_windows") or {"count": 0, "length_mm": 0}
    owl = sorted(round(s["length_mm"]) for s in ow.get("samples", []))
    owwidth = sorted(round(s.get("width_mm") or 0) for s in ow.get("samples", []))
    print(f"== page {page}: status {B.get('status')}/{A.get('status')} bands {len(bb)} -> {len(ab)} "
          f"(len {m(sum(b['length_mm'] for b in bb.values()))} -> {m(sum(b['length_mm'] for b in ab.values()))} m)")
    print("  windows:", [(w["thickness_mm"], w["low_mm"], w["high_mm"]) for w in (A.get("measures") or {}).get("windows") or []])
    print("  windows(before same?):", (B.get("measures") or {}).get("windows") == (A.get("measures") or {}).get("windows"))
    for (tb, ta), (n, L) in sorted(changed.items(), key=str): print(f"  changed {tb} -> {ta}: {n} bands {m(L)} m")
    for (tb, c), (n, L) in sorted(undecided.items(), key=str): print(f"  undecided (before {tb}) choices {list(c)}: {n} bands {m(L)} m")
    print(f"  undecided total: {sum(v[0] for v in undecided.values())} bands {m(sum(v[1] for v in undecided.values()))} m;"
          f" thickness_ambiguous field {A.get('thickness_ambiguous')}")
    print(f"  outside_windows: {ow['count']} bands {m(ow['length_mm'])} m; sample lengths(mm) {owl}; widths(mm) {owwidth}")
    print(f"  lost {len(lost)}: " + "; ".join(f"{b['orient']} w{b['width_mm']} t{b['thickness_mm']} L{b['length_mm']} {b['kind']}/{b['edges']}" for b in sorted(lost, key=lambda b: -b['length_mm'])))
    print(f"  gained {len(gained)}: " + "; ".join(f"{b['orient']} w{b['width_mm']} t{b['thickness_mm']} ch{b.get('thickness_choices')} L{b['length_mm']} {b['kind']}" for b in sorted(gained, key=lambda b: -b['length_mm'])))
    diff = {r: (exb.get(r), exa.get(r)) for r in set(exb) | set(exa) if exb.get(r) != exa.get(r)}
    print("  excluded changed:", diff)
    # 厚さは同じで、ほかの列（place・symbols）が変わった帯
    other = Counter()
    for k in set(bb) & set(ab):
        for f in ("place", "symbols", "kind", "edges", "line", "offset_mm"):
            if bb[k].get(f) != ab[k].get(f) and not (f == "symbols" and ab[k].get("thickness_choices")) and not (f == "symbols" and bb[k]["thickness_mm"] != ab[k]["thickness_mm"]):
                other[f] += 1
    print("  other field changes:", dict(other))
