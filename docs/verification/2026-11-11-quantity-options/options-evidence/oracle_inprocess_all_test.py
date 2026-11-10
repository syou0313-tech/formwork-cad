"""独立期待値（oracle_options.py・変更しない）を、全 6 組の設定で製品の関数に直接通す（2026-11-11 選択肢の段）。

前の段（engine-evidence/oracle_inprocess_test.py）と同じ作り方: 部材・階・原点・設定は oracle_options.run_set と同じで、
作成は ORM、計算は処理担当と同じ 2 つの呼び出し（run_optimized_pipeline(force_recalc=True)＋
EstimationService.calculate_project）、読み出しは GET /calculation と同じ CalculationService.get_formwork_report。
HTTP・公開の口は使わない。違いは組を 6 つ全部（beam_through・wall を含む）にしたことと、確定前の確認の
コードを組ごとに残すこと。

置き方（run_source.py が凍結したソースを /app に読み取り専用で付ける）:
  <src>/tests/test_zz_oracle_inprocess_all.py                       ← このファイル
  <src>/tests/qo/2026-11-11-quantity-options/oracle_options.py      ← 写し（変更しない）
  <src>/tests/qo/2026-11-06-standard-quantities/oracle.py           ← 写し（変更しない）
出力: /proof/oracle-inprocess-options.json
"""
import importlib.util
import json
import re
import sys
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

from src.db.models import Floor, Member, Opening, Project
from src.services.calculation_scope_review import project_calculation_scope
from src.services.calculation_service import CalculationService
from src.services.estimation_service import EstimationService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial

ORACLE = Path('/app/tests/qo/2026-11-11-quantity-options/oracle_options.py')
spec = importlib.util.spec_from_file_location('oracle_options', ORACLE)
oracle = importlib.util.module_from_spec(spec)
sys.modules['oracle_options'] = oracle
spec.loader.exec_module(oracle)
OUT = Path('/proof/oracle-inprocess-options.json')
PROFILES = tuple(oracle.PROFILES)  # default, explicit_default, ns_first, same_floor, beam_through, wall


def as_decimal(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return Decimal(repr(value))


async def run_set(db, org, user, profile, set_name, groups):
    settings = oracle.PROFILES[profile]['settings']
    project = Project(id=uuid4(), name=f'qo-{profile}-{set_name}', organization_id=org.id,
                      created_by=user.id, settings=dict(settings))
    db.add(project)
    floors = {}
    for name, elevation in oracle.FLOORS[set_name]:
        floors[name] = Floor(id=uuid4(), project_id=project.id, name=name, elevation=float(elevation))
        db.add(floors[name])
    await db.flush()
    chosen = []
    for index, group in enumerate(groups):
        if profile in group['skip']:
            continue
        origin = oracle.origin_of(index)
        for m in group['members']:
            geometry = None
            if m['geometry'] is not None:
                pairs = re.findall(r"(-?[0-9.]+) (-?[0-9.]+)", m['geometry'])
                geometry = "POLYGON((" + ",".join(f"{Decimal(a) + origin[0]} {Decimal(b) + origin[1]}" for a, b in pairs) + "))"
            member = Member(id=uuid4(), floor_id=floors[m['floor']].id, name=m['key'], type=m['type'],
                            width=float(m['width']), depth=float(m['depth']), height=float(m['height']),
                            pos_x=float(m['pos_x'] + origin[0]), pos_y=float(m['pos_y'] + origin[1]),
                            pos_z=float(m['pos_z']), properties=m['properties'],
                            bottom_face_policy=m['bottom_face_policy'], geometry=geometry)
            db.add(member)
            await db.flush()
            for opening in m['openings']:
                db.add(Opening(id=uuid4(), member_id=member.id, shape='rect', **opening))
        chosen.append(group)
    await db.commit()
    await Spatial.run_optimized_pipeline(db, project.id, force_recalc=True)
    await EstimationService.calculate_project(db, project.id)
    report = await CalculationService.get_formwork_report(db, project.id, 'standard')
    scope = await project_calculation_scope(db, project)
    by_name = {}
    for row in report.get('details') or []:
        by_name.setdefault(row.get('name'), []).append(row)
    rows = []
    for group in chosen:
        for m in group['members']:
            exp = oracle.expected_for(m, settings)
            found = by_name.get(m['key'], [])
            row = found[0] if len(found) == 1 else {}
            area, volume = as_decimal(row.get('formwork_area')), as_decimal(row.get('concrete_volume'))
            status_ok = row.get('calculation_status') == m['expected_status']
            if m['expected_status'] == 'calculated':
                area_ok = status_ok and area is not None and area == exp['area']
                vol_ok = status_ok and volume is not None and volume == exp['vol']
            else:
                area_ok = vol_ok = status_ok
            rows.append({'profile': profile, 'set': set_name, 'target': group['target'], 'group': group['title'],
                         'key': m['key'], 'type': m['type'], 'floor': m['floor'],
                         'expected_area': str(exp['area']), 'product_area': row.get('formwork_area'),
                         'area_difference': (str(area - exp['area']) if area is not None and exp['area'] is not None
                                             else None),
                         'expected_volume': str(exp['vol']), 'product_volume': row.get('concrete_volume'),
                         'volume_difference': (str(volume - exp['vol']) if volume is not None and exp['vol'] is not None
                                               else None),
                         'status': row.get('calculation_status'), 'area_source': row.get('area_source'),
                         'match': bool(area_ok and vol_ok), 'rows_found': len(found),
                         'expectation': 'alt' if exp is not m['base'] else 'base', 'rule': exp['rule']})
    issues = sorted({i['code'] for i in scope['issues']})
    return rows, issues


async def test_oracle_inprocess_all_profiles(async_db_session, test_organization, test_user):
    db = async_db_session
    problems = oracle.self_check()
    assert not problems, problems
    sets = oracle.group_sets()
    rows, issues = [], {}
    for profile in PROFILES:
        for set_name in oracle.PROFILES[profile]['sets']:
            r, i = await run_set(db, test_organization, test_user, profile, set_name, sets[set_name])
            rows.extend(r)
            issues[f'{profile}/{set_name}'] = i
    summary = {}
    for row in rows:
        s = summary.setdefault(row['profile'], {'members': 0, 'match': 0, 'mismatch_keys': []})
        s['members'] += 1
        s['match'] += int(row['match'])
        if not row['match']:
            s['mismatch_keys'].append(f"{row['set']}/{row['key']}")
    OUT.write_text(json.dumps({'profiles': list(PROFILES), 'members_total': len(rows),
                               'matches': sum(r['match'] for r in rows), 'summary_by_profile': summary,
                               'rows': rows, 'scope_issue_codes': issues},
                              ensure_ascii=False, indent=1))
