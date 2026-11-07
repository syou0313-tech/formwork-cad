# 手計算（独立）。公共建築数量積算基準 第4編第2章第2節の条文どおりに箱の面を数える。製品のコードを使わない
import json,sys,itertools
from decimal import Decimal as D, ROUND_HALF_UP
M=json.load(open(sys.argv[1]))
for m in M:
    m["z1"]=m["top"]; m["z0"]=round(m["top"]-m["h"],6)
# 同じ種類の梁の順序: 東西方向が先、次に南、西の順（製品のコードを見ず、計画の文言どおり）
M.sort(key=lambda m:(0 if (m["x1"]-m["x0"])>=(m["y1"]-m["y0"]) else 1,m["y0"],m["x0"]))
RANK={"FND":1,"FGB":2,"PIT":2,"SLB":3,"COL":4,"BEM":5,"WAL":6}  # 基準の躯体の区分の順: 独立基礎→基礎梁→底盤→柱→梁
EPS=1e-9
def rects_union_area(rs):
    if not rs: return 0.0
    xs=sorted({r[0] for r in rs}|{r[1] for r in rs}); ys=sorted({r[2] for r in rs}|{r[3] for r in rs}); a=0.0
    for i in range(len(xs)-1):
        for j in range(len(ys)-1):
            if any(r[0]<=xs[i]+EPS and r[1]>=xs[i+1]-EPS and r[2]<=ys[j]+EPS and r[3]>=ys[j+1]-EPS for r in rs): a+=(xs[i+1]-xs[i])*(ys[j+1]-ys[j])
    return a
def faces(m):
    t=m["type"]; x0,x1,y0,y1,z0,z1=m["x0"],m["x1"],m["y0"],m["y1"],m["z0"],m["z1"]
    F=[]
    if t!="SLB":
        F+= [("東",0,x1,+1,(y0,y1,z0,z1)),("西",0,x0,-1,(y0,y1,z0,z1)),("北",1,y1,+1,(x0,x1,z0,z1)),("南",1,y0,-1,(x0,x1,z0,z1))]
    if t in("BEM","PIT") or (t=="SLB" and m.get("policy")!="exclude"):
        F.append(("底",2,z0,-1,(x0,x1,y0,y1)))
    return F
def bounds(n,axis):
    return {0:(n["x0"],n["x1"]),1:(n["y0"],n["y1"]),2:(n["z0"],n["z1"])}[axis]
def contact(m,f,n):
    """面 f に部材 n が接している範囲。n がこの面の外側へ出ているか、面に接している時だけ"""
    name,axis,pos,sign,(a0,a1,b0,b1)=f
    lo,hi=bounds(n,axis)
    if sign>0 and not (lo<=pos+EPS and hi>pos-EPS): return None
    if sign<0 and not (hi>=pos-EPS and lo<pos+EPS): return None
    # n が面の内側だけにあって面を覆わない場合を除く（面が n の表面と同じ向きで内側）
    if sign>0 and hi<=pos+EPS and lo<pos-EPS: return None
    if sign<0 and lo>=pos-EPS and hi>pos+EPS: return None
    other=[i for i in (0,1,2) if i!=axis]
    n0,n1=bounds(n,other[0]); n2,n3=bounds(n,other[1])
    r=(max(a0,n0),min(a1,n1),max(b0,n2),min(b1,n3))
    if r[0]>=r[1]-EPS or r[2]>=r[3]-EPS: return None
    return r
def inside_region(f,n):
    """面 f のうち、部材 n の中に入っている範囲。面が n の表面と揃っていても、その手前の立体は n の中"""
    name,axis,pos,sign,(a0,a1,b0,b1)=f
    lo,hi=bounds(n,axis)
    if not (lo-EPS<=pos<=hi+EPS): return None
    # 面の内側（部材の側）に n が広がっている時だけ。外側にだけ接している相手は中に入っていない
    if sign>0 and not lo<pos-EPS: return None
    if sign<0 and not hi>pos+EPS: return None
    other=[i for i in (0,1,2) if i!=axis]
    n0,n1=bounds(n,other[0]); n2,n3=bounds(n,other[1])
    r=(max(a0,n0),min(a1,n1),max(b0,n2),min(b1,n3))
    return r if r[0]<r[1]-EPS and r[2]<r[3]-EPS else None
def same_width(m,n,f):
    return abs((m["x1"]-m["x0"])-(n["x1"]-n["x0"]))<1e-6 if f[1]==1 else abs((m["y1"]-m["y0"])-(n["y1"]-n["y0"]))<1e-6
out=[]
for m in M:
    tot=0.0; det=[]
    for f in faces(m):
        a0,a1,b0,b1=f[4]; gross=(a1-a0)*(b1-b0); cut=[]; 
        # 1) さきの部分の中にある所は面が無い（内法）
        for n in M:
            if n is m: continue
            rm,rn=RANK[m["type"]],RANK[n["type"]]
            if not (rn<rm or (rn==rm and M.index(n)<M.index(m))): continue
            if m["type"]=="SLB" and n["type"]=="COL": continue
            r=inside_region(f,n) or contact(m,f,n)
            if r: cut.append(r)
        earlier_cut=list(cut)
        # 2) 残った面の接続部を基準で判定する
        long_axis=0 if (m["x1"]-m["x0"])>(m["y1"]-m["y0"]) else 1
        for n in M:
            if n is m: continue
            r=contact(m,f,n)
            if not r: continue
            rm,rn=RANK[m["type"]],RANK[n["type"]]
            if rn<rm or (rn==rm and M.index(n)<M.index(m)): continue
            if m["type"] in("FGB","BEM") and f[1]==long_axis: cut.append(r); continue   # 端の接続部は拾わない
            if {m["type"],n["type"]}<={"FGB","BEM","SLB"} and "SLB" in (m["type"],n["type"]):
                # 梁と床板、基礎梁等と底盤。床は他の梁に切られている所には無いので、その範囲は接続部にならない
                pieces=[r]
                for q in M:
                    # この面に接している別の梁が床を切っている所には床が無い（その範囲は梁の接続として判定する）
                    if q is m or q is n or q["type"] not in("FGB","BEM") or not contact(m,f,q): continue
                    if q["z0"]>r[2]+EPS or q["z1"]<r[3]-EPS: continue
                    if not (bounds(n,f[1])[0]<bounds(q,f[1])[1] and bounds(n,f[1])[1]>bounds(q,f[1])[0]): continue
                    q0,q1=bounds(q,[i for i in (0,1,2) if i!=f[1]][0])
                    nxt=[]
                    for p0,p1,p2,p3 in pieces:
                        if q1<=p0+EPS or q0>=p1-EPS: nxt.append((p0,p1,p2,p3)); continue
                        if q0>p0+EPS: nxt.append((p0,q0,p2,p3))
                        if q1<p1-EPS: nxt.append((q1,p1,p2,p3))
                    pieces=nxt
                cut.extend(pieces); continue
            if m["type"]=="COL" and n["type"]=="BEM" and same_width(m,n,f): cut.append(r); continue
            ra=(r[1]-r[0])*(r[3]-r[2])-(rects_union_area(earlier_cut+[r])-rects_union_area(earlier_cut) and 0)
            # 接続部の面積は、さきの部分に取られて残った面の上で測る
            ra=rects_union_area(earlier_cut+[r])-rects_union_area(earlier_cut)
            if ra>1.0+1e-9: cut.append(r)
        if f[0]=="底":
            cut=[]
            for n in M:
                if n is m: continue
                r=contact(m,f,n)
                if r: cut.append(r)
        net=gross-rects_union_area(cut); tot+=net; det.append(f"{f[0]}{gross:.2f}-{gross-net:.2f}")
    # 体積
    v=(m["x1"]-m["x0"])*(m["y1"]-m["y0"])*(m["z1"]-m["z0"])
    earlier=[n for n in M if n is not m and (RANK[n["type"]]<RANK[m["type"]] or (RANK[n["type"]]==RANK[m["type"]] and M.index(n)<M.index(m)))]
    # 重なりの体積（z 方向の層ごとに和集合）
    zs=sorted({m["z0"],m["z1"]}|{c for n in earlier for c in (n["z0"],n["z1"]) if m["z0"]<c<m["z1"]})
    ov=0.0
    for i in range(len(zs)-1):
        mid=(zs[i]+zs[i+1])/2
        rs=[(max(m["x0"],n["x0"]),min(m["x1"],n["x1"]),max(m["y0"],n["y0"]),min(m["y1"],n["y1"])) for n in earlier if n["z0"]<=mid<=n["z1"]]
        rs=[r for r in rs if r[0]<r[1]-EPS and r[2]<r[3]-EPS]
        ov+=rects_union_area(rs)*(zs[i+1]-zs[i])
    out.append(dict(type=m["type"],name=m["name"],rx=m["rx"],ry=m["ry"],area=float(D(str(round(tot,9))).quantize(D("0.01"),ROUND_HALF_UP)),vol=float(D(str(round(v-ov,9))).quantize(D("0.001"),ROUND_HALF_UP)),gross_vol=round(v,3),det=" ".join(det)))
json.dump(out,open(sys.argv[2],"w"),ensure_ascii=False,indent=0)
print("手計算 型枠",round(sum(o['area'] for o in out),2),"体積",round(sum(o['vol'] for o in out),3))
