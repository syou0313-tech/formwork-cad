#!/usr/bin/env python3
"""数量の指摘の主担当による確認。期待値は製品コードを使わない手計算。"""
import sys,json,time
sys.path.insert(0,'/tmp/claude-1000/-home-syou/b2ff00d0-78cf-4b1b-8987-4aefdc6452c4/scratchpad/audit/work/verify')
from v import *
o=C(xff='198.51.100.48'); o.login('owner-f@audit-f.example.com')
def recalc(pid,w=60):
    c,t,_=o.req('POST',f'/api/projects/{pid}/calculation/recalc'); tid=t.get('task_id') if isinstance(t,dict) else None
    for i in range(w):
        time.sleep(1.5)
        c,x,_=o.req('GET',f'/api/spatial-calc/tasks/{tid}')
        if isinstance(x,dict) and x.get('status') in('COMPLETED','FAILED','CANCELLED'): return x.get('status')
    return 'timeout'
def mems(pid):
    c,g,_=o.req('GET',f'/api/projects/{pid}'); return {m['name']:m for f in g['floors'] for m in f['members']}
def mk(name,policy=None):
    c,p,_=o.req('POST','/api/projects',{'name':name}); pid=p['id']; fid=p['floors'][0]['id']
    if policy: o.req('PUT',f'/api/projects/{pid}',{'settings':{'edge_face_policy':policy}})
    return pid,fid
def add(fid,**m):
    c,j,_=o.req('POST',f'/api/floors/{fid}/members',m); assert c==200,(c,j); return j
print('--- A 小口: 梁で四周を受ける床（自由端なし）。床 6.0×6.0×0.15、梁 0.3×0.7 が四周、柱 0.6 角 4 本')
def frame(fid):
    # 外形 6.6×6.6（柱芯 6.0）。床は梁の内側に収める（内法 5.4+…）: 梁の内面に接する床 5.7×5.7
    for n,x,y in (('C1',0,0),('C2',6,0),('C3',0,6),('C4',6,6)):
        add(fid,type='COL',name=n,width=0.6,depth=0.6,height=3.0,pos_x=x,pos_y=y,pos_z=1.5)
    add(fid,type='GIR',name='G1',width=5.4,depth=0.3,height=0.7,pos_x=3,pos_y=0,pos_z=2.65)
    add(fid,type='GIR',name='G2',width=5.4,depth=0.3,height=0.7,pos_x=3,pos_y=6,pos_z=2.65)
    add(fid,type='GIR',name='G3',width=0.3,depth=5.4,height=0.7,pos_x=0,pos_y=3,pos_z=2.65)
    add(fid,type='GIR',name='G4',width=0.3,depth=5.4,height=0.7,pos_x=6,pos_y=3,pos_z=2.65)
    add(fid,type='SLB',name='S1',width=5.7,depth=5.7,height=0.15,pos_x=3,pos_y=3,pos_z=2.925)
res={}
for pol in ('exclude',None,'include'):
    pid,fid=mk(f'主担当小口{pol}',pol); frame(fid); time.sleep(4); st=recalc(pid)
    ms=mems(pid); c,cal,_=o.req('GET',f'/api/projects/{pid}/calculation')
    res[pol]={k:ms[k]['formwork_area'] for k in ('C1','G1','G3','S1')}
    print(f'  方針 {pol}: 状態 {st} 合計 {cal.get("total_formwork_area")}㎡ 部材 {res[pol]}')
    if pol is None:
        c,s,_=o.req('GET',f'/api/projects/{pid}/calculation-scope'); print('   未設定の範囲確認',s.get('summary'),[i.get('code') for i in s.get('issues',[])][:6])
        c,a,_=o.req('POST',f'/api/projects/{pid}/approve',{'safety_factor':1.0,'comment':'','scope_fingerprint':s.get('fingerprint')}); print('   未設定のまま承認',c)
    if pol=='include':
        c,r,_=o.req('GET',f'/api/projects/{pid}/calculation-reasons'); rows=r if isinstance(r,list) else r.get('reasons',r.get('items',[]))
        sid=ms['S1']['id']; print('   床 S1 の根拠',[x.get('reasoning','')[:120] for x in rows if x.get('member_id')==sid][:4])
print('  手計算（床）: 底面 5.7×5.7=32.49㎡。四周は梁に接するので自由端なし。')
print('--- B 1.0㎡ 超の接続: 柱 1.2 角×高 3.0 の両側に 幅 0.9×せい 1.2 の梁（接触 1.08㎡×2）')
pid,fid=mk('主担当接続','exclude')
add(fid,type='COL',name='C',width=1.2,depth=1.2,height=3.0,pos_x=0,pos_y=0,pos_z=1.5)
add(fid,type='GIR',name='GL',width=4.0,depth=0.9,height=1.2,pos_x=-2.6,pos_y=0,pos_z=2.4)
add(fid,type='GIR',name='GR',width=4.0,depth=0.9,height=1.2,pos_x=2.6,pos_y=0,pos_z=2.4)
time.sleep(4); st=recalc(pid); ms=mems(pid); c,r,_=o.req('GET',f'/api/projects/{pid}/calculation-reasons')
print('  状態',st,'柱 採用',ms['C']['formwork_area'],'B',ms['C'].get('formwork_area_sfcgal'),' 手計算: 周長4.8×3.0=14.40、接続 1.08㎡×2 を控除すれば 12.24')
c,s,_=o.req('GET',f'/api/projects/{pid}/calculation-scope'); print('  範囲確認',s.get('summary'))
print('--- C 手動ロックの抜け: 開口が壁より大きい計算失敗の壁をロック→承認')
pid,fid=mk('主担当ロック','exclude')
w=add(fid,type='WAL',name='W-BAD',width=2.0,depth=0.2,height=1.0,pos_x=0,pos_y=0,pos_z=0.5)
c,op,_=o.req('POST',f"/api/members/{w['id']}/openings",{'type':'WINDOW','name':'O','width':3.0,'height':1.0,'offset_x':0,'offset_z':0}); print('  開口',c,str(op)[:80] if c>=300 else '')
add(fid,type='COL',name='C-OK',width=0.6,depth=0.6,height=3.0,pos_x=5,pos_y=0,pos_z=1.5)
time.sleep(4); st=recalc(pid); c,cal,_=o.req('GET',f'/api/projects/{pid}/calculation'); c,s,_=o.req('GET',f'/api/projects/{pid}/calculation-scope')
print('  失敗後',st,cal.get('completion'),'blockers',s['summary']['blockers'],[i.get('code') for i in s['issues']][:4])
ms=mems(pid); x=dict(ms['W-BAD']); x['is_locked']=True; c,j,_=o.req('PUT',f"/api/members/{x['id']}",x); print('  ロック',c)
time.sleep(4); st=recalc(pid); c,cal,_=o.req('GET',f'/api/projects/{pid}/calculation'); c,s,_=o.req('GET',f'/api/projects/{pid}/calculation-scope')
ms=mems(pid); print('  ロック後',st,cal.get('completion'),'壁の面積',ms['W-BAD']['formwork_area'],'blockers',s['summary']['blockers'],'can_approve',s['summary']['can_approve'])
c,a,_=o.req('POST',f'/api/projects/{pid}/approve',{'safety_factor':1.0,'comment':'','scope_fingerprint':s.get('fingerprint')}); print('  承認',c,str(a)[:110])
print('--- D 段数未入力の階段')
pid,fid=mk('主担当階段','exclude')
add(fid,type='STA',name='ST1',width=1.2,depth=3.0,height=1.75,pos_x=0,pos_y=0,pos_z=0.875)
time.sleep(4); st=recalc(pid); ms=mems(pid); c,cal,_=o.req('GET',f'/api/projects/{pid}/calculation'); c,s,_=o.req('GET',f'/api/projects/{pid}/calculation-scope')
print('  状態',st,'面積',ms['ST1']['formwork_area'],'要確認',ms['ST1'].get('needs_review'),'completion',cal.get('completion'),'issues',[i.get('code') for i in s['issues']][:4],'can_approve',s['summary']['can_approve'])
