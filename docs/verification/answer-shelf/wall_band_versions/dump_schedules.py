"""DB の写しから案件の member_schedules の行を {key: rows} の JSON に書く（読むだけ）"""
import gzip, json, sys
path, project, key, out = sys.argv[1:5]
mode = None; cols = None; rows = []
def unesc(v): return None if v == "\\N" else v.replace("\\\\", "\\")
with gzip.open(path, "rt", encoding="utf-8") as f:
    for line in f:
        if line.startswith("COPY public."):
            name = line.split()[1]; cols = line[line.index("(")+1:line.index(")")].split(", ")
            mode = name == "public.member_schedules"; continue
        if line.startswith("\\."): mode = False; continue
        if not mode: continue
        d = dict(zip(cols, line.rstrip("\n").split("\t")))
        if d["project_id"] != project: continue
        r = {k: unesc(v) for k, v in d.items()}
        for k in ("width", "depth", "thickness"):
            if r.get(k) is not None:
                try: r[k] = float(r[k])
                except ValueError: pass
        rows.append(r)
json.dump({key: rows}, open(out, "w"), ensure_ascii=False)
print(len(rows), "schedule rows", "cols", cols)
