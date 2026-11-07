import json,sys
c=json.load(open(sys.argv[1],encoding='utf-8')); h=json.load(open(sys.argv[2])); 
D=c['details']; rows=[]; used=set()
for o in h:
    # 位置は人が直したので、種別・名前・幅奥行で対応付ける
    cand=[d for i,d in enumerate(D) if i not in used and d['type']==o['type'] and d['name']==o['name']]
    # 位置が最も近いもの
    t=json.load(open(sys.argv[3]))
    k=[m for m in t if m['type']==o['type'] and m['name']==o['name'] and m['rx']==o['rx'] and m['ry']==o['ry']][0]
    cx,cy=(k['x0']+k['x1'])/2,(k['y0']+k['y1'])/2
    best=min(cand,key=lambda d:abs(d['pos_x']-cx)+abs(d['pos_y']-cy)); used.add(D.index(best))
    rows.append((o,best))
print(f"{'種別':4}{'名前':6}{'製品㎡':>8}{'手計算':>8}{'差':>8} |{'製品m³':>8}{'手計算':>8}{'差':>8}  内訳")
ga=gv=0
for o,d in rows:
    a=d['formwork_area'] or 0; v=d['concrete_volume'] or 0
    ga+=a-o['area']; gv+=v-o['vol']
    print(f"{o['type']:4}{o['name']:6}{a:8.2f}{o['area']:8.2f}{a-o['area']:8.2f} |{v:8.3f}{o['vol']:8.3f}{v-o['vol']:8.3f}  {d['calculation_status']} {o['det']}")
print("合計差",round(ga,2),round(gv,3),"製品合計",c['total_formwork_area'],c['total_concrete_volume'],c['completion'])
