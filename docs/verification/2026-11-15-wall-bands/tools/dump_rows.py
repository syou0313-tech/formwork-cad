"""DB の写し（pg_dump の gz）から、案件の部材の行（page_frames の入力の形）と図面の頁の仕分けを JSON に書き出す（読むだけ）。"""
import gzip, json, sys
path, wanted, out = sys.argv[1], sys.argv[2].split(","), sys.argv[3]
mode = None; cols = None; floors = {}; rows = []; drawings = {}
def unesc(v): return None if v == "\\N" else v.replace("\\\\", "\\")
with gzip.open(path, "rt", encoding="utf-8") as f:
    for line in f:
        if line.startswith("COPY public."):
            name = line.split()[1]; cols = line[line.index("(")+1:line.index(")")].split(", ")
            mode = name if name in ("public.members", "public.floors", "public.drawings") else None; continue
        if line.startswith("\\."): mode = None; continue
        if not mode: continue
        d = dict(zip(cols, line.rstrip("\n").split("\t")))
        if mode == "public.floors":
            if any(d["project_id"].startswith(w) for w in wanted): floors[d["id"]] = d["project_id"]
        elif mode == "public.drawings":
            if any(d["project_id"].startswith(w) for w in wanted):
                drawings[d["id"]] = {"project": d["project_id"], "filename": d["filename"], "page_count": int(d["page_count"]),
                                     "page_roles": json.loads(unesc(d["page_roles"])) if d["page_roles"] != "\\N" else None}
        elif d["floor_id"] in floors and d["source_drawing_id"] != "\\N":
            ai = unesc(d.get("ai_extracted", "\\N"))
            rows.append({"project": floors[d["floor_id"]], "type": d["type"], "source_drawing_id": d["source_drawing_id"],
                         "source_page": int(d["source_page"]) if d["source_page"] != "\\N" else None,
                         "source_bbox": json.loads(d["source_bbox"]) if d["source_bbox"] != "\\N" else None,
                         "ai_extracted": json.loads(ai) if ai else None, "pos_x": float(d["pos_x"]), "pos_y": float(d["pos_y"]),
                         "floor_id": d["floor_id"], "is_deleted": d.get("is_deleted") == "t"})
json.dump({"rows": rows, "drawings": drawings}, open(out, "w"), ensure_ascii=False)
print(len(rows), "rows", len(drawings), "drawings")
