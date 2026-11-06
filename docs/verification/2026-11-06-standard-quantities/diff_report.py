import json,collections,sys
O=sys.argv[1]
a=json.load(open(O+'/live-old.json')); b=json.load(open(O+'/live-new.json'))
rows=[]; all_d=collections.Counter(); top=[]
tot_old=tot_new=0
for i,pid in enumerate(a,1):
    pa,pb=a[pid],b.get(pid,{})
    ad,bd=pa.get('adopted',{}),pb.get('adopted',{})
    if not ad and not bd:
        rows.append((f"案件{i:02d}",0,0,0,0,0,{},{},pa.get('task'),pb.get('task'))); continue
    deltas=collections.defaultdict(float); counts=collections.Counter(); st=collections.Counter(); soa=sob=0.0
    for k in set(ad)|set(bd):
        x=ad.get(k) or {}; y=bd.get(k) or {}
        xs,ys=x.get('calculation_status'),y.get('calculation_status')
        xa=(x.get('formwork_area') or 0) if xs=='calculated' else 0
        ya=(y.get('formwork_area') or 0) if ys=='calculated' else 0
        soa+=xa; sob+=ya
        if xs!=ys: st[f"{xs}→{ys}"]+=1
        if abs(xa-ya)>1e-9:
            t=x.get('type') or y.get('type'); deltas[t]+=ya-xa; counts[t]+=1
            top.append((abs(ya-xa),f"案件{i:02d}",t,round(xa,2),round(ya,2)))
    rows.append((f"案件{i:02d}",len(pa.get('members',[])),round(soa,2),round(sob,2),round(sob-soa,2),sum(counts.values()),{k:round(v,2) for k,v in deltas.items()},dict(counts),pa.get('task'),pb.get('task'),st,round(100*(sob-soa)/soa,2) if soa else 0,pa.get('seconds'),pb.get('seconds'),(pa.get('totals') or {}).get('total_concrete_volume'),(pb.get('totals') or {}).get('total_concrete_volume')))
for r in rows: print(r)
print('--- 差の大きい部材'); [print(t) for t in sorted(top,reverse=True)[:12]]
