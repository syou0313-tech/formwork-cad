#!/usr/bin/env python3
import sys,json,time
sys.path.insert(0,'/tmp/claude-1000/-home-syou/b2ff00d0-78cf-4b1b-8987-4aefdc6452c4/scratchpad/audit/work/verify')
from v import *
m=C(); m.login('member-d@audit-d.example.com')
def wait(tid):
    for i in range(30):
        time.sleep(2)
        c,t,_=m.req('GET',f'/api/spatial-calc/tasks/{tid}')
        if isinstance(t,dict) and t.get('status') in('COMPLETED','FAILED','CANCELLED','SUCCESS'): return t
    return t
c,p,_=m.req('POST','/api/projects',{'name':'主担当検証再取込'}); pid=p['id']; fid=p['floors'][0]['id']
c,j,_=m.req('POST',f'/api/projects/{pid}/floors/{fid}/import/ai?use_mock=true&mode=replace',data=b''); t=wait(j['task_id'])
c,g,_=m.req('GET',f'/api/projects/{pid}'); ms=g['floors'][0]['members']
print('初回取込',t.get('status'),'部材',len(ms),[(x['name'],x.get('source_page'),x.get('needs_review')) for x in ms][:3])
x=dict([y for y in ms if y['name']=='C2'][0]); x['width']=0.75
c,j,_=m.req('PUT',f"/api/members/{x['id']}",x); print('表と同じ全項目の編集',c,json.dumps(j,ensure_ascii=False)[:110] if c!=200 else '')
x['source_page']=None; x['source_bbox']=None
if c!=200:
    c,j,_=m.req('PUT',f"/api/members/{x['id']}",x); print('出所を空にして編集',c)
time.sleep(6)
c,j,_=m.req('POST',f'/api/projects/{pid}/floors/{fid}/import/ai?use_mock=true&mode=replace',data=b''); t=wait(j['task_id'])
print('再取込',t.get('status'),'結果',json.dumps(t.get('result'),ensure_ascii=False)[:200] if isinstance(t,dict) else '')
c,g,_=m.req('GET',f'/api/projects/{pid}'); ms=g['floors'][0]['members']
print('総数',len(ms),'C2',[(y['width'],round(y.get('pos_x') or 0,2),round(y.get('pos_y') or 0,2)) for y in ms if y['name']=='C2'])
print('--- 組織分離の抜き取り')
o=C(xff='198.51.100.36'); o.login('owner-c@audit-c.example.com')
c,pc,_=o.req('POST','/api/projects',{'name':'組織c側'}); pc_id=pc['id']; fc=pc['floors'][0]['id']
c,mc,_=o.req('POST',f'/api/floors/{fc}/members',{'type':'COL','name':'X','width':0.6,'height':3.0,'depth':0.6})
for meth,path,body in (('GET',f'/api/projects/{pc_id}',None),('GET',f'/api/projects/{pc_id}/calculation',None),('GET',f'/api/floors/{fc}/members',None),('PUT',f"/api/members/{mc['id']}",dict(mc,width=0.9)),('DELETE',f"/api/members/{mc['id']}",None),('POST',f'/api/projects/{pc_id}/calculation/recalc',None),('DELETE',f'/api/projects/{pc_id}',None),('GET',f'/api/projects/{pc_id}/drawings',None),('GET',f'/api/projects/{pc_id}/snapshots',None)):
    c,j,_=m.req(meth,path,js=body); print(f'  組織d の担当者 → 組織c: {meth} {path.split(pc_id)[-1] if pc_id in path else path[:24]} → {c}')
c,g,_=o.req('GET',f'/api/projects/{pc_id}'); print('組織c の部材は不変',[(y['name'],y['width']) for y in g['floors'][0]['members']])
