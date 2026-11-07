# 読取の質を変えた回答を作る。誤りは本物のモデルの過去の結果（2026-10-08）に出たものを使う
import json,sys,copy
base=json.load(open(sys.argv[1],encoding="utf-8")); mode=sys.argv[2]; out=sys.argv[3]
ms=base["members"]
def find(name,rx=None,ry=None):
    r=[m for m in ms if m["name"]==name and (rx is None or abs(m["relative_x"]-rx)<.01) and (ry is None or abs(m["relative_y"]-ry)<.01)]
    assert r,(name,rx,ry); return r
if mode=="errors":
    for m in find("C1"):   # 過去の結果: 柱 C1 を 0.6×1.1 と読んだ
        m["width"],m["depth"]=0.6,1.1
        m["input_evidence"]["dimension_candidates"]=[{"basis":"unknown","width":0.6,"depth":1.1,"height":None,"source_text":"C1"}]
    m=find("FB3")[0]; m["length_m"]=0.65                       # 過去の結果: FB3 の長さ 0.65
    m=find("FB2")[0]; m["width"]=0.5;m["height"]=2.05;m["depth"]=2.05   # 過去の結果: FB2 を 0.5、2.05
    m["input_evidence"]["dimension_candidates"]=[{"basis":"unknown","width":0.5,"depth":2.05,"height":2.05,"top_m":-0.15,"source_text":"FB2"}]
    m=find("FCG3",ry=12.95)[0]; m["length_m"]=2.62              # 過去の結果: FCG3 の長さ 2.62
    m=find("FG3",ry=3.675)[0]; m["height"]=2.16;m["depth"]=2.16 # 数字の読み違い
    for c in m["input_evidence"]["dimension_candidates"]:
        if c["basis"]=="shop": c["height"]=2.16;c["depth"]=2.16
    m=find("F1",rx=0,ry=7.35)[0]; m["height"]=2.04              # 数字の読み違い
    m["input_evidence"]["dimension_candidates"][0]["height"]=2.04
elif mode=="dropped":
    drop=[find("F1",rx=-7.4,ry=12.95)[0],find("FG2")[0],find("C4",ry=19.7)[0]]
    base["members"]=[m for m in ms if not any(m is d for d in drop)]
    for i,m in enumerate(base["members"]): m["pickup_order"]=i+1
json.dump(base,open(out,"w",encoding="utf-8"),ensure_ascii=False)
print(mode,len(base["members"]))
