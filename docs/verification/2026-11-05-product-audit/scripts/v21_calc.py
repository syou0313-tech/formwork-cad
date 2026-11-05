#!/usr/bin/env python3
import sys,json,time
sys.path.insert(0,'/tmp/claude-1000/-home-syou/b2ff00d0-78cf-4b1b-8987-4aefdc6452c4/scratchpad/audit/work/verify')
from v import *
exec(open('/tmp/claude-1000/-home-syou/b2ff00d0-78cf-4b1b-8987-4aefdc6452c4/scratchpad/audit/work/verify/v20_calc.py').read().split("print('--- A")[0].split('from v import *')[1])
def adopted(pid):
    c,cal,_=o.req('GET',f'/api/projects/{pid}/calculation')
    rows=cal.get('details') or cal.get('results') or []
    return cal,{r.get('name') or r.get('member_name'):(r.get('formwork_area') if r.get('formwork_area') is not None else r.get('area')) for r in rows},rows
print('--- A2 小口の部材別（採用値）')
for pol in ('exclude','include'):
    pid,fid=mk(f'主担当小口2{pol}',pol)
    for n,x,y in (('C1',0,0),('C2',6,0),('C3',0,6),('C4',6,6)):
        add(fid,type='COL',name=n,width=0.6,depth=0.6,height=3.0,pos_x=x,pos_y=y,pos_z=1.5)
    add(fid,type='GIR',name='G1',width=5.4,depth=0.3,height=0.7,pos_x=3,pos_y=0,pos_z=2.65)
    add(fid,type='GIR',name='G2',width=5.4,depth=0.3,height=0.7,pos_x=3,pos_y=6,pos_z=2.65)
    add(fid,type='GIR',name='G3',width=0.3,depth=5.4,height=0.7,pos_x=0,pos_y=3,pos_z=2.65)
    add(fid,type='GIR',name='G4',width=0.3,depth=5.4,height=0.7,pos_x=6,pos_y=3,pos_z=2.65)
    add(fid,type='SLB',name='S1',width=5.7,depth=5.7,height=0.15,pos_x=3,pos_y=3,pos_z=2.925)
    time.sleep(4); recalc(pid); cal,ad,rows=adopted(pid)
    if pol=='exclude': print('  行の項目例',list(rows[0].keys())[:16])
    print(' ',pol,'合計',cal.get('total_formwork_area'),{k:ad.get(k) for k in('C1','G1','G3','S1')})
print('--- B2 1.0㎡ 超の接続（採用値）')
pid,fid=mk('主担当接続2','exclude')
add(fid,type='COL',name='C',width=1.2,depth=1.2,height=3.0,pos_x=0,pos_y=0,pos_z=1.5)
add(fid,type='GIR',name='GL',width=4.0,depth=0.9,height=1.2,pos_x=-2.6,pos_y=0,pos_z=2.4)
add(fid,type='GIR',name='GR',width=4.0,depth=0.9,height=1.2,pos_x=2.6,pos_y=0,pos_z=2.4)
time.sleep(4); recalc(pid); cal,ad,_=adopted(pid); print('  採用',ad,'合計',cal.get('total_formwork_area'),'手計算の柱 12.24（控除あり）/ 14.40（控除なし）')
print('--- C2 寸法を変えてからロック→承認')
pid,fid=mk('主担当ロック2','exclude')
m=add(fid,type='COL',name='C',width=0.6,depth=0.6,height=3.0,pos_x=0,pos_y=0,pos_z=1.5)
time.sleep(4); recalc(pid); cal,ad,_=adopted(pid); print('  高さ 3.0 の採用',ad)
ms=mems(pid); x=dict(ms['C']); x['height']=4.0; x['pos_z']=2.0; x['is_locked']=True
c,j,_=o.req('PUT',f"/api/members/{x['id']}",x); print('  高さ 4.0 にしてロック',c)
time.sleep(4); st=recalc(pid); cal,ad,_=adopted(pid); ms=mems(pid); c,s,_=o.req('GET',f'/api/projects/{pid}/calculation-scope')
print('  再計算後 高さ',ms['C']['height'],'採用',ad,'手計算(高さ4.0)=9.60','completion',cal.get('completion'),'blockers',s['summary']['blockers'],'issues',[i.get('code') for i in s['issues']][:3])
c,a,_=o.req('POST',f'/api/projects/{pid}/approve',{'safety_factor':1.0,'comment':'','scope_fingerprint':s.get('fingerprint')}); print('  承認',c,str(a)[:90])
print('--- D2 段数未入力の階段')
pid,fid=mk('主担当階段2','exclude')
add(fid,type='STR',name='ST1',width=1.2,depth=3.0,height=1.75,pos_x=0,pos_y=0,pos_z=0.875)
time.sleep(4); st=recalc(pid); ms=mems(pid); cal,ad,_=adopted(pid); c,s,_=o.req('GET',f'/api/projects/{pid}/calculation-scope')
print('  状態',st,'採用',ad,'要確認',ms['ST1'].get('needs_review'),'completion',cal.get('completion'),'issues',[i.get('code') for i in s['issues']][:4],'can_approve',s['summary']['can_approve'])
c,r,_=o.req('GET',f'/api/projects/{pid}/calculation-reasons'); rows=r if isinstance(r,list) else r.get('reasons',r.get('items',[])); print('  根拠',[x.get('reasoning','')[:90] for x in rows][:3])
print('--- E 785 部材案件の別途検算（点検担当が作成した案件）')
d=C(xff='198.51.100.49'); d.login('owner-d@audit-d.example.com')
c,l,_=d.req('GET','/api/projects'); pj=[p for p in (l.get('projects') if isinstance(l,dict) else l)]; big=sorted(pj,key=lambda p:-(p.get('member_count') or 0))[:1]
print('  最大案件の部材数',[(p.get('member_count')) for p in big])
if big:
    c,s,_=d.req('GET',f"/api/projects/{big[0]['id']}/calculation-scope"); print('  範囲確認',s.get('summary'))
    from collections import Counter
    print('  問題の種類',Counter(i.get('code') for i in s.get('issues',[])).most_common(4))
