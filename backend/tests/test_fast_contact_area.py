"""接触面積の高速経路（区間演算）の回帰テスト（2026-08-06）

固定する仕様:
- 部材ソリッドは軸平行の直方体、その面は軸平行の矩形。この形に限れば、面を法線方向へ
  0.25mm（2026-11-12 まで 1mm）押し込んだ矩形と相手ソリッドの交差面積は **区間の重なりだけで厳密に決まる**。
  SFCGAL の 3D ブーリアン（1回あたり約25ms）を解く必要がない
- 前提が崩れる形（軸平行でない相手・矩形でない面）は **必ず従来の SFCGAL 経路へ落ちる**。
  速度のために数量の正しさを譲らない。外接直方体で近似すると接触面積が過大になり、
  控除が効きすぎて数量が下振れする（＝請求できるはずの型枠が消える）
- どちらの経路を通ったかは contact_method 列に残す（黙って遅い方へ落ちない）

なぜこの設計にしたか（2026-08-06 の実測・両案件で全ペアを1件ずつ突き合わせ）:
    基準 45e3180f（157部材・3階）   2,244ペア   71.06秒 → 0.70秒
    フィクスチャ cd781ad8（785部材・5階） 11,220ペア  365.65秒 → 2.32秒
    SFCGAL の値との差は最大 1.76e-5 m²（SFCGAL 側の三角形分割による丸め誤差）で、
    接続部控除の閾値（1.0㎡）の判定が変わる行は両案件とも 0 件＝数量は動かない。
"""
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db.models import Floor, Member, Project
from src.db.queries import spatial_queries as sq

# 梁の端面が柱に接触する最小構成。手計算できる値にしてある。
#   柱 C1: 0.9(X) × 1.0(Y) × 3.5(H)  中心(0, 0, 1.75)   → x -0.45..0.45 / y -0.5..0.5 / z 0..3.5
#   梁 G1: 6.0(X) × 0.4(Y) × 0.8(H)  中心(3.0, 0, 3.1)  → x  0..6      / y -0.2..0.2 / z 2.7..3.5
# 梁の -X 面（x=0・y -0.2..0.2・z 2.7..3.5）を -X 方向へ 0.25mm 押し込むと x=-0.00025 で、
# 柱の x 区間 -0.45..0.45 の内側に入る。接触面積は残り2軸の重なりの積:
#   y: (-0.2..0.2) ∩ (-0.5..0.5) = 0.4 ／ z: (2.7..3.5) ∩ (0..3.5) = 0.8 → 0.32 m²
EXPECTED_END_FACE_CONTACT = 0.4 * 0.8


async def _seed_beam_on_column(db, org, user):
    """柱1本・梁1本を作り、本番と同じクエリでソリッドまで生成する"""
    project = Project(id=uuid4(), organization_id=org.id,
                      name="接触面積の高速経路テスト", created_by=user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    col = Member(id=uuid4(), floor_id=floor.id, type="COL", name="C1",
                 width=0.9, depth=1.0, height=3.5,
                 pos_x=0.0, pos_y=0.0, pos_z=1.75)
    beam = Member(id=uuid4(), floor_id=floor.id, type="GIR", name="G1",
                  width=6.0, depth=0.4, height=0.8,
                  pos_x=3.0, pos_y=0.0, pos_z=3.1)
    db.add_all([project, floor, col, beam])
    await db.commit()

    # 立体の作り方は本番と同一にする（ここで別の作り方をすると、テストだけ通る形になる）
    await db.execute(sq.GENERATE_POLYGONS, {"project_id": str(project.id)})
    await db.execute(sq.GENERATE_SOLIDS, {"project_id": str(project.id)})
    await db.commit()
    return project, col, beam


async def _create_helpers(db):
    """pg_temp のヘルパー関数群。本番（compute_formwork_breakdown）と同じ顔ぶれを作る"""
    for stmt in (sq.CREATE_CALC_NORMAL_FUNC, sq.CREATE_CALC_AREA_FUNC,
                 sq.CREATE_COPLANAR_OVERLAP_FUNC,
                 sq.CREATE_OUTWARD_NORMAL_FUNC, sq.CREATE_PRIORITY_FUNC,
                 sq.CREATE_CONTACT_AREA_FUNC, sq.CREATE_IS_AXIS_BOX_FUNC,
                 sq.CREATE_FAST_CONTACT_FUNC, sq.CREATE_PLANAR_FACE_METRICS_FUNC,
                 sq.CREATE_WALL_PLANAR_FACES_FUNC, sq.CREATE_PLANAR_CONTACT_AREA_FUNC):
        await db.execute(stmt)


class TestFastContactArea:
    async def test_uses_fast_path_and_matches_hand_calculation(
            self, async_db_session, test_organization, test_user):
        """通常の部材（軸平行の直方体）は高速経路を通り、値は手計算と一致する"""
        project, _col, beam = await _seed_beam_on_column(
            async_db_session, test_organization, test_user)
        await _create_helpers(async_db_session)

        rows = (await async_db_session.execute(
            sq.CALC_FACE_CONTACTS, {"project_id": str(project.id)})).all()
        assert rows, "面が1つも出ていない（ソリッド生成が失敗している）"

        contacts = [r for r in rows if r.other_id is not None]
        assert contacts, "梁と柱の接触が1件も検出されていない"

        # 全ペアが高速経路。1件でも SFCGAL へ落ちたらこの形では設計どおりでない
        assert all(r.contact_method == "fast" for r in contacts), \
            f"高速経路から外れた: {[r.contact_method for r in contacts]}"
        assert all(r.contact_method is None for r in rows if r.other_id is None), \
            "接触相手が無い行に経路が付いている"

        # 梁の端面（0.4 × 0.8）が柱に接触する
        end_face = [r for r in contacts
                    if r.member_type == "GIR" and r.other_type == "COL"
                    and abs(float(r.contact_area) - EXPECTED_END_FACE_CONTACT) < 1e-9]
        assert end_face, (
            "梁の端面と柱の接触 0.32 m² が出ていない: "
            f"{[(r.member_type, r.other_type, float(r.contact_area)) for r in contacts]}")

    async def test_fast_and_sfcgal_agree_on_every_pair(
            self, async_db_session, test_organization, test_user):
        """同じペアを両方の方法で解いた値が一致する（置き換えても数量が動かない根拠）"""
        project, _col, _beam = await _seed_beam_on_column(
            async_db_session, test_organization, test_user)
        await _create_helpers(async_db_session)

        # CALC_FACE_CONTACTS と同じ面・同じ相手に対し、両方の関数を並べて評価する
        rows = (await async_db_session.execute(text("""
            WITH faces AS (
                SELECT m.id, m.type, d.geom AS face_geom,
                       pg_temp.calc_outward_normal(
                           d.geom, ST_Centroid(ST_CollectionExtract(m.solid_geometry, 3))) AS n
                FROM members m
                JOIN floors f ON m.floor_id = f.id
                CROSS JOIN LATERAL ST_Dump(m.solid_geometry) d
                WHERE f.project_id = CAST(:pid AS uuid)
            )
            SELECT pg_temp.safe_contact_area(
                       fc.face_geom, ST_X(fc.n), ST_Y(fc.n), ST_Z(fc.n), m2.solid_geometry) AS slow,
                   pg_temp.fast_contact_area(
                       fc.face_geom, ST_X(fc.n), ST_Y(fc.n), ST_Z(fc.n), m2.solid_geometry) AS fast
            FROM faces fc
            JOIN members m2 ON m2.id <> fc.id
            JOIN floors f2 ON m2.floor_id = f2.id AND f2.project_id = CAST(:pid AS uuid)
        """), {"pid": str(project.id)})).all()
        assert rows, "比較対象のペアが無い"

        for r in rows:
            slow, fast = float(r.slow), float(r.fast)
            assert slow >= 0, "SFCGAL 側が判定不能を返した（前提が崩れている）"
            assert fast >= 0, "区間演算側が適用外を返した（軸平行のはずの面で起きてはいけない）"
            # 差は SFCGAL の三角形分割による丸め。実案件の実測上限が 1.76e-5 m²
            assert abs(slow - fast) < 1e-4, f"値が食い違う: sfcgal={slow} fast={fast}"
            # 接続部控除の閾値（1.0㎡）をまたがないこと＝数量の判定が変わらない
            assert (slow > 1.0) == (fast > 1.0), \
                f"控除するか否かが変わる: sfcgal={slow} fast={fast}"

    async def test_non_rect_face_falls_back_to_sfcgal(
            self, async_db_session, test_organization, test_user):
        """面が矩形でなくなったら、その面だけ SFCGAL へ落ちる（片側条件の固定）。

        相手側（is_box=false）のフォールバックは下のテストが固定しているが、
        面側（is_axis_rect=false）は別の分岐なので独立に固定する。
        減算後の net_geometry を模して、梁の断面を三角形（三角柱）に差し替える:
        - 斜辺の側面   = 法線が軸に平行でない → is_axis_rect=false → SFCGAL
        - 底面（三角） = 法線は -Z だが面積が外接矩形の半分 → is_axis_rect=false → SFCGAL
        - y=-0.2 の側面 = 軸平行の矩形のまま → 高速経路
        同じ部材の中で面の形に応じて経路が分かれることを確認する。
        """
        project, _col, beam = await _seed_beam_on_column(
            async_db_session, test_organization, test_user)
        # 三角柱: 元の梁と同じ包絡（x0..6 / y-0.2..0.2 / z2.7..3.5）で断面だけ三角形
        await async_db_session.execute(text("""
            UPDATE members SET net_geometry = ST_Translate(
                ST_Extrude(ST_GeomFromText(
                    'POLYGON((0 -0.2, 6 -0.2, 0 0.2, 0 -0.2))'), 0, 0, 0.8),
                0, 0, 2.7)
            WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(beam.id)})
        await async_db_session.commit()
        await _create_helpers(async_db_session)

        rows = (await async_db_session.execute(
            sq.CALC_FACE_CONTACTS, {"project_id": str(project.id)})).all()
        beam_methods = {r.contact_method for r in rows
                        if r.other_id is not None and r.member_type == "GIR"}
        # 柱の周辺に矩形面（y=-0.2）と非矩形面（斜辺・三角底面）の両方が掛かるため、
        # 経路は必ず混在する。どちらかしか出ないなら分岐が働いていない
        assert "sfcgal" in beam_methods, \
            f"非矩形の面が SFCGAL へ落ちていない: {beam_methods}"
        assert "fast" in beam_methods, \
            f"矩形のままの面まで SFCGAL へ落ちている: {beam_methods}"
        # 落ちた面でも接触面積は必ず求まる（-1 の判定不能を出さない）
        for r in rows:
            if r.other_id is not None and r.contact_method == "sfcgal":
                assert float(r.contact_area) >= 0

    async def test_threshold_agreement_above_one_sqm(
            self, async_db_session, test_organization, test_user):
        """接触が控除閾値 1.0 m² を超えるケースで両経路の値と判定が一致する。

        既存の突き合わせテストは接触が最大 0.36 m² で、閾値比較
        `(slow > 1.0) == (fast > 1.0)` が常に False 同士＝恒真だった（敵対レビュー指摘）。
        手計算 1.6 m²（> 1.0）の接触を作り、閾値の「控除する」側でも
        両経路が同じ判定になることを固定する。
        """
        project, _col, beam = await _seed_beam_on_column(
            async_db_session, test_organization, test_user)
        # 梁の +Y 側面（y=0.2・6.0×0.8）に幅広の柱を横付けする:
        #   柱 C2: x 1..3 / y 0.2..2.2 / z 0..3.5
        #   接触 = x重なり (1..3)=2.0 × z重なり (2.7..3.5)=0.8 → 1.6 m²
        c2 = Member(id=uuid4(), floor_id=beam.floor_id, type="COL", name="C2",
                    width=2.0, depth=2.0, height=3.5,
                    pos_x=2.0, pos_y=1.2, pos_z=1.75)
        async_db_session.add(c2)
        await async_db_session.commit()
        await async_db_session.execute(sq.GENERATE_POLYGONS, {"project_id": str(project.id)})
        await async_db_session.execute(sq.GENERATE_SOLIDS, {"project_id": str(project.id)})
        await async_db_session.commit()
        await _create_helpers(async_db_session)

        rows = (await async_db_session.execute(
            sq.CALC_FACE_CONTACTS, {"project_id": str(project.id)})).all()
        big = [r for r in rows
               if r.other_id is not None and r.member_type == "GIR"
               and getattr(r, "other_name", None) == "C2"]
        assert big, "梁×C2 の接触が検出されていない"
        # 高速経路で 1.6 m² が出ること（手計算と一致・閾値 1.0 を超える）
        vals = sorted(float(r.contact_area) for r in big)
        assert any(abs(v - 1.6) < 1e-9 for v in vals), f"1.6 m² が出ていない: {vals}"
        assert all(r.contact_method == "fast" for r in big)
        # 同じペアを SFCGAL で解いても閾値判定（>1.0）が一致すること
        slow = (await async_db_session.execute(text("""
            WITH beam_face AS (
                SELECT d.geom AS face_geom,
                       pg_temp.calc_outward_normal(
                           d.geom, ST_Centroid(ST_CollectionExtract(m.solid_geometry, 3))) AS n
                FROM members m
                CROSS JOIN LATERAL ST_Dump(m.solid_geometry) d
                WHERE m.id = CAST(:beam_id AS uuid)
            )
            SELECT pg_temp.safe_contact_area(
                       bf.face_geom, ST_X(bf.n), ST_Y(bf.n), ST_Z(bf.n),
                       (SELECT solid_geometry FROM members WHERE id = CAST(:c2_id AS uuid)))
            FROM beam_face bf
            WHERE ST_Y(bf.n) > 0.999999
        """), {"beam_id": str(beam.id), "c2_id": str(c2.id)})).scalar()
        assert slow is not None and float(slow) >= 0
        assert abs(float(slow) - 1.6) < 1e-4, f"SFCGAL 側が 1.6 と食い違う: {slow}"
        assert (float(slow) > 1.0) is True  # 両経路とも「控除する」側で一致

    async def test_non_box_partner_falls_back_to_sfcgal(
            self, async_db_session, test_organization, test_user):
        """相手が軸平行の直方体でなくなったら、黙って近似せず SFCGAL へ落とす"""
        project, col, _beam = await _seed_beam_on_column(
            async_db_session, test_organization, test_user)
        # 柱を Z 軸まわりに 30 度回す＝頂点が外接直方体の隅から外れる。
        # 外接直方体で近似すると接触面積が実際より大きくなり、控除が効きすぎる
        await async_db_session.execute(text("""
            UPDATE members SET solid_geometry = ST_RotateZ(solid_geometry, pi()/6)
            WHERE id = CAST(:mid AS uuid)
        """), {"mid": str(col.id)})
        await async_db_session.commit()
        await _create_helpers(async_db_session)

        rows = (await async_db_session.execute(
            sq.CALC_FACE_CONTACTS, {"project_id": str(project.id)})).all()
        methods = {r.contact_method for r in rows if r.other_id is not None
                   and r.other_type == "COL"}
        assert methods == {"sfcgal"}, \
            f"回した柱が相手なのに高速経路を使っている: {methods}"

    async def test_is_axis_aligned_box_rejects_non_boxes(self, async_db_session):
        """箱の判定そのもの。判定を誤ると数量が静かにずれるので単体で固定する"""
        await _create_helpers(async_db_session)
        row = (await async_db_session.execute(text("""
            SELECT
              -- 本番と同じ作り方の押し出し直方体
              pg_temp.is_axis_aligned_box(
                  ST_Extrude(ST_MakeEnvelope(0, 0, 1, 2, 0), 0, 0, 3)) AS plain_box,
              -- 平行移動しても直方体のまま
              pg_temp.is_axis_aligned_box(
                  ST_Translate(ST_Extrude(ST_MakeEnvelope(0, 0, 1, 2, 0), 0, 0, 3),
                               5, 5, 5)) AS moved_box,
              -- 斜めに回した立体（頂点が外接直方体の隅から外れる）
              pg_temp.is_axis_aligned_box(
                  ST_RotateZ(ST_Extrude(ST_MakeEnvelope(0, 0, 1, 2, 0), 0, 0, 3),
                             pi()/6)) AS rotated,
              -- 高さが潰れた立体（面の表裏を区間だけでは決められない）
              pg_temp.is_axis_aligned_box(
                  ST_Extrude(ST_MakeEnvelope(0, 0, 1, 2, 0), 0, 0, 0.0000001)) AS flat,
              -- 立体ですらないもの
              pg_temp.is_axis_aligned_box(
                  ST_GeomFromText('POLYGON Z((0 0 0, 1 0 0, 1 1 0, 0 0 0))')) AS not_solid,
              pg_temp.is_axis_aligned_box(NULL) AS null_input,
              -- 四角錐: 底面を対角線で2枚に割った6パッチ・頂点5個は全て単位立方体の隅
              -- ＝「6面・全頂点が隅上」だけの旧判定では箱と誤判定された反例
              -- （2026-08-06 敵対レビューで構成・頂点数8の条件で弾く）
              pg_temp.is_axis_aligned_box(ST_GeomFromText(
                  'POLYHEDRALSURFACE Z(
                     ((0 0 0, 1 0 0, 1 1 0, 0 0 0)),
                     ((0 0 0, 1 1 0, 0 1 0, 0 0 0)),
                     ((0 0 0, 1 0 0, 0 0 1, 0 0 0)),
                     ((1 0 0, 1 1 0, 0 0 1, 1 0 0)),
                     ((1 1 0, 0 1 0, 0 0 1, 1 1 0)),
                     ((0 1 0, 0 0 0, 0 0 1, 0 1 0)))')) AS pyramid,
              -- 内部を横切る仕切り面を持つ形（8隅・6パッチだが1枚が境界上にない）
              pg_temp.is_axis_aligned_box(ST_GeomFromText(
                  'POLYHEDRALSURFACE Z(
                     ((0 0 0, 1 0 0, 1 0 1, 0 0 1, 0 0 0)),
                     ((0 1 0, 1 1 0, 1 1 1, 0 1 1, 0 1 0)),
                     ((0 0 0, 0 1 0, 0 1 1, 0 0 1, 0 0 0)),
                     ((1 0 0, 1 1 0, 1 1 1, 1 0 1, 1 0 0)),
                     ((0 0 0, 1 0 0, 1 1 0, 0 1 0, 0 0 0)),
                     ((0 0 0, 1 0 0, 1 1 1, 0 1 1, 0 0 0)))')) AS diagonal_lid
        """))).first()
        assert row.plain_box is True
        assert row.moved_box is True
        assert row.rotated is False
        assert row.flat is False
        assert row.not_solid is False
        assert row.null_input is False
        assert row.pyramid is False, "四角錐を箱と誤判定（過大控除＝数量下振れの穴）"
        assert row.diagonal_lid is False, "斜めの蓋を持つ形を箱と誤判定"

    async def test_fast_contact_area_reports_unsupported_input(self, async_db_session):
        """軸に平行でない面には -1（判定不能）を返す。

        -1 は safe_contact_area の失敗時と同じ値で、Python 層は「控除しない
        （数量は多め＝施工者の安全側）」に倒す。0 を返すと『接触なし』と読めてしまい、
        解けなかった事実が消える。
        """
        await _create_helpers(async_db_session)
        value = (await async_db_session.execute(text("""
            SELECT pg_temp.fast_contact_area(
                ST_GeomFromText('POLYGON Z((0 0 0, 1 1 0, 1 1 3, 0 0 3, 0 0 0))'),
                0.7071, 0.7071, 0.0,
                ST_Extrude(ST_MakeEnvelope(-1, -1, 1, 1, 0), 0, 0, 3))
        """))).scalar()
        assert value == -1

    async def test_query_keeps_fallback_branch(self):
        """高速経路が「条件つき」であることを SQL の構造として固定する。

        条件を外して常に区間演算にすると、減算で欠けた面や複合形状の相手を
        外接直方体で近似することになり、控除が過大になる（数量が下振れする）。
        """
        src = sq.CALC_FACE_CONTACTS.text
        assert "is_axis_rect" in src, "面が矩形かの判定が消えている"
        assert "is_box" in src, "相手が直方体かの判定が消えている"
        assert "pg_temp.fast_contact_area" in src, "高速経路が消えている"
        assert "pg_temp.safe_contact_area" in src, "SFCGAL のフォールバックが消えている"
        assert "contact_method" in src, "どちらの経路を通ったかの記録が消えている"
        # 階を限定する版でも同じ分岐であること（片方だけ最適化されると数量が階で割れる）
        one_floor = sq.CALC_FACE_CONTACTS_ONE_FLOOR.text
        assert "pg_temp.fast_contact_area" in one_floor
        assert "pg_temp.safe_contact_area" in one_floor


@pytest.mark.parametrize("initial", ["on", "off"])
async def test_floor_contact_disables_jit_only_for_the_floor_query(
        async_db_session, test_organization, test_user, initial):
    """階ごとの長い文のコンパイルを省き、呼び出し元の設定に戻す。"""
    from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2

    db = async_db_session
    project, _, beam = await _seed_beam_on_column(db, test_organization, test_user)
    await db.execute(text(f"SET LOCAL jit = {initial}"))
    seen = []

    async def observe(done, total, _floor_name):
        seen.append((done, total, (await db.execute(text("SHOW jit"))).scalar_one()))

    _, breakdown = await SpatialCalculationServiceV2.compute_formwork_breakdown(
        db, project.id, on_floor_progress=observe)
    assert seen == [(1, 1, "off")]
    assert (await db.execute(text("SHOW jit"))).scalar_one() == initial
    assert any(c["contact_area"] == pytest.approx(EXPECTED_END_FACE_CONTACT)
               for c in breakdown[str(beam.id)]["contacts"])
