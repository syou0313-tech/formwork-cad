#!/usr/bin/env python3
import sys,json,time
sys.path.insert(0,'/tmp/claude-1000/-home-syou/b2ff00d0-78cf-4b1b-8987-4aefdc6452c4/scratchpad/audit/work/verify')
from v import *
py=r"""
import ezdxf,sys,io
d=ezdxf.new('R2010'); m=d.modelspace()
def rect(x,y,w,h,l):
    m.add_lwpolyline([(x,y),(x+w,y),(x+w,y+h),(x,y+h)],close=True,dxfattribs={'layer':l})
rect(0,0,0.6,0.6,'COLUMN'); rect(6,0,0.6,0.6,'COLUMN'); rect(0.6,0.15,5.4,0.3,'BEAM'); rect(0,1,6.6,6.0,'SLAB'); rect(0,8,6.6,0.2,'WALL'); rect(10,10,0.9,0.9,'FURNITURE')
s=io.StringIO(); d.write(s); sys.stdout.write(s.getvalue())
"""
r=sh('docker exec -i fwaudit-backend python -',py); dxf=r.stdout.encode(); assert b'LWPOLYLINE' in dxf, r.stderr[-300:]
print('合成 DXF:',len(dxf),'bytes（柱2・梁1・スラブ1・壁1・家具1）')
m=C(); m.login('member-d@audit-d.example.com')
c,p,_=m.req('POST','/api/projects',{'name':'主担当検証DXF'}); print('案件作成',c); pid=p['id']
floors=p.get('floors') or []
if not floors:
    c,f,_=m.req('POST',f'/api/projects/{pid}/floors',{'name':'1F','elevation':0,'story_height':3.0}); print('階作成',c,str(f)[:120]); fid=f['id']
else:
    fid=floors[0]['id']; print('階は自動作成',floors[0].get('name'))
body,h=multipart({}, {'file':('v5.dxf','application/dxf',dxf)})
c,j,d=m.req('POST',f'/api/projects/{pid}/floors/{fid}/import/dxf',data=body,headers=h)
print('DXF 取込',c,d,'秒',{k:(v if not isinstance(v,(list,dict)) else '...') for k,v in j.items()} if isinstance(j,dict) else j)
c,fl,_=m.req('GET',f'/api/projects/{pid}')
mem=[]
for f in fl.get('floors',[]):
    mem+=f.get('members',[])
if not mem:
    c,ml,_=m.req('GET',f'/api/floors/{fid}/members'); mem=ml if isinstance(ml,list) else ml.get('members',[]) if isinstance(ml,dict) else []
print('部材:',[(x.get('type'),x.get('name'),x.get('width'),x.get('height'),x.get('depth'),'確認',x.get('is_confirmed'),'要確認',x.get('needs_review'),'出所',x.get('source_page')) for x in mem])
c,t,_=m.req('POST',f'/api/projects/{pid}/calculation/recalc'); print('再計算要求',c,str(t)[:160])
for i in range(40):
    time.sleep(3)
    c,calc,_=m.req('GET',f'/api/projects/{pid}/calculation')
    comp=calc.get('completion') if isinstance(calc,dict) else None
    if comp and comp.get('status')=='complete': break
print('集計 completion:',json.dumps(comp,ensure_ascii=False)[:300])
print('集計 主要値:',{k:calc.get(k) for k in calc if k in('total_formwork_area','total_concrete_volume','total_area','total_volume')})
c,s,_=m.req('GET',f'/api/projects/{pid}/calculation-scope')
print('範囲確認:',c,'issues',json.dumps(s.get('issues'),ensure_ascii=False)[:400],'summary',json.dumps(s.get('summary'),ensure_ascii=False)[:400])
fp=s.get('fingerprint')
c,a,_=m.req('POST',f'/api/projects/{pid}/approve',{'safety_factor':1.0,'comment':'','scope_fingerprint':fp})
print('承認（member-d・部材確認ゼロ）:',c,json.dumps(a,ensure_ascii=False)[:300])
