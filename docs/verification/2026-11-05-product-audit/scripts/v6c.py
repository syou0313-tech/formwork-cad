#!/usr/bin/env python3
import sys,json,time
sys.path.insert(0,'/tmp/claude-1000/-home-syou/b2ff00d0-78cf-4b1b-8987-4aefdc6452c4/scratchpad/audit/work/verify')
from v import *
F='/tmp/claude-1000/-home-syou/b2ff00d0-78cf-4b1b-8987-4aefdc6452c4/scratchpad/audit/work/sec-input/files/'
m=C(); m.login('owner-d@audit-d.example.com')
c,p,_=m.req('POST','/api/projects',{'name':'主担当検証編集3'}); pid=p['id']; fid=p['floors'][0]['id']
data=open(F+'padded_9mb.pdf','rb').read()
body,h=multipart({},{'file':('p.pdf','application/pdf',data)})
c,d,_=m.req('POST',f'/api/projects/{pid}/drawings',data=body,headers=h); did=d['id']
c,mem,_=m.req('POST',f'/api/floors/{fid}/members',{'type':'COL','name':'C1','width':0.6,'height':3.0,'depth':0.6,'source_drawing_id':did,'source_page':1})
mid=mem['id']
def full(**kw):
    c,g,_=m.req('GET',f'/api/projects/{pid}')
    x=dict([y for f in g['floors'] for y in f.get('members',[]) if y['id']==mid][0]); x.update(kw); return x
time.sleep(6)
c,j,_=m.req('PUT',f'/api/members/{mid}',full(width=0.65)); print('図面がある間の更新',c,j.get('width') if c==200 else j)
time.sleep(6)
c,j,_=m.req('DELETE',f"/api/projects/{pid}/drawings/{did}"); print('（6 秒待って）図面削除',c)
time.sleep(1)
x=full(); print('削除後の出所',{k:x.get(k) for k in('source_drawing_id','source_page')})
c,j,_=m.req('PUT',f'/api/members/{mid}',full(width=0.75)); print('図面削除後の更新（画面と同じ全項目）',c,json.dumps(j,ensure_ascii=False)[:170] if c!=200 else j.get('width'))
time.sleep(2)
c,j,_=m.req('PUT',f'/api/members/{mid}',full(is_locked=True)); print('図面削除後のロック',c,json.dumps(j,ensure_ascii=False)[:170] if c!=200 else j.get('is_locked'))
print('--- 編集直後の連続操作（同じ部材・間隔なし）')
c,mem2,_=m.req('POST',f'/api/floors/{fid}/members',{'type':'COL','name':'C2','width':0.6,'height':3.0,'depth':0.6})
mid2=mem2['id']; time.sleep(6)
def full2(**kw):
    c,g,_=m.req('GET',f'/api/projects/{pid}')
    x=dict([y for f in g['floors'] for y in f.get('members',[]) if y['id']==mid2][0]); x.update(kw); return x
for gap in (0,0.5,1,2,4):
    time.sleep(6)
    c1,_,_=m.req('PUT',f'/api/members/{mid2}',full2(width=0.61+gap/100))
    time.sleep(gap)
    c2,j2,_=m.req('PUT',f'/api/members/{mid2}',full2(width=0.70+gap/100))
    print(f'連続編集 間隔{gap}秒: 1回目 {c1} / 2回目 {c2}', '' if c2==200 else json.dumps(j2,ensure_ascii=False)[:90])
