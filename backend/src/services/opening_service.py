"""
開口部処理サービス

基準の開口規則を既定とし、案件閾値に従う開口部面積の処理

ルール:
- 面積が案件閾値以下: 控除しない（未設定時は0.5m²）
- 面積が案件閾値超: 控除する
- 控除する場合、小口面積は相殺として加算しない

翔理論準拠:
- 全ての計算ステップをログに記録
- 計算根拠を可視化
"""
import json
import logging
from math import pi
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.services.spatial_calculation_service_v2 import jis_round
from src.services.calculation_constants import SMALL_OPENING_THRESHOLD, resolve_small_opening_threshold

logger = logging.getLogger(__name__)

class OpeningProcessingService:
    """
    開口部処理サービス

    案件ごとの開口控除下限を適用する。
    """

    @staticmethod
    async def process_openings(
        db: AsyncSession,
        member_id: UUID,
        wall_thickness: float,
        project_id: UUID | None = None,
    ) -> dict:
        """
        部材の開口部を処理し、型枠面積への影響を計算

        Args:
            db: データベースセッション
            member_id: 部材ID
            wall_thickness: 壁厚（m）
            project_id: プロジェクトID（計算根拠ログ用、省略時はDB参照）

        Returns:
            dict: {
                "total_deduction": 控除面積,
                "total_edge_area": 計算上の見込面積（数量には加算しない）,
                "openings": [各開口の詳細],
                "reasons": [計算根拠]
            }
        """
        # project_id が未指定なら DB から取得
        if project_id is None:
            pid_result = await db.execute(text("""
                SELECT f.project_id FROM members m
                JOIN floors f ON m.floor_id = f.id
                WHERE m.id = :mid
            """), {"mid": member_id})
            pid_row = pid_result.first()
            project_id = pid_row[0] if pid_row else None

        settings_row = (await db.execute(text(
            "SELECT settings FROM projects WHERE id = :pid"
        ), {"pid": project_id})).first() if project_id else None
        threshold = resolve_small_opening_threshold(settings_row.settings if settings_row else None)
        threshold_label = f"{threshold:g}"

        # 開口部を取得
        sql = text("""
            SELECT id, name, type, width, height, area, shape, diameter
            FROM openings
            WHERE member_id = :member_id
        """)
        result = await db.execute(sql, {"member_id": member_id})
        openings = result.fetchall()

        total_deduction = 0.0
        total_edge_area = 0.0
        processed_openings = []
        reasons = []

        for opening in openings:
            # area 列（円形開口は π/4·d²）を SSoT に、無ければ従来の width×height
            # （A式/B式の控除判定と同じ規則・S9 2026-08-07）
            opening_area = (float(opening.area) if opening.area is not None
                            else opening.width * opening.height)

            if opening_area <= threshold:
                # 案件の控除下限以下は控除しない。
                is_deducted = False
                deduction = 0.0
                edge_area = 0.0
                reason = (
                    f"開口{opening.name}: "
                    f"面積{jis_round(opening_area, 2)}m² ≤ {threshold_label}m² → 控除しない "
                    f"（案件の開口控除下限による）"
                )
            else:
                # 案件の控除下限を超える開口を控除する。
                is_deducted = True
                deduction = opening_area

                # 小口面積 = 周長 × 壁厚
                perimeter = (pi * float(opening.diameter)
                             if opening.shape == "circle" and opening.diameter
                             else 2 * (opening.width + opening.height))
                edge_area = perimeter * wall_thickness

                # 注意: 公共建築数量積算基準では小口は「相殺」扱いのため通常加算しない
                # ただし、特殊な契約条件では加算する場合もある
                reason = (
                    f"開口{opening.name}: "
                    f"面積{jis_round(opening_area, 2)}m² > {threshold_label}m² → 控除 "
                    f"（周長{jis_round(perimeter, 2)}m × 壁厚{wall_thickness}m = "
                    f"小口{jis_round(edge_area, 2)}m²は相殺）"
                )

            total_deduction += deduction
            total_edge_area += edge_area
            reasons.append(reason)

            processed_openings.append({
                "id": str(opening.id),
                "name": opening.name,
                "type": opening.type,
                "area": jis_round(opening_area, 2),
                "is_deducted": is_deducted,
                "deduction": jis_round(deduction, 2),
                "edge_area": jis_round(edge_area, 2),
            })

            # DBに計算結果を保存
            update_sql = text("""
                UPDATE openings
                SET area = :area,
                    is_deducted = :is_deducted,
                    edge_area = :edge_area
                WHERE id = :opening_id
            """)
            await db.execute(update_sql, {
                "opening_id": opening.id,
                "area": opening_area,
                "is_deducted": is_deducted,
                "edge_area": edge_area,
            })

            # 計算根拠をログに記録
            if project_id:
                await OpeningProcessingService.log_calculation_reason(
                    db=db,
                    project_id=project_id,
                    member_id=member_id,
                    calculation_type="opening_deduction",
                    rule_applied=f"小開口控除下限 {threshold_label}m²ルール（案件設定・未設定時は基準値）",
                    input_values={
                        "opening_name": opening.name,
                        "width": opening.width,
                        "height": opening.height,
                        "area": jis_round(opening_area, 2),
                        "threshold": threshold,
                        "wall_thickness": wall_thickness,
                    },
                    output_value=jis_round(deduction, 2),
                    reasoning=reason,
                )

        await db.commit()

        return {
            "total_deduction": jis_round(total_deduction, 2),
            "total_edge_area": jis_round(total_edge_area, 2),
            "openings": processed_openings,
            "reasons": reasons,
        }

    @staticmethod
    async def process_all_openings_for_project(
        db: AsyncSession,
        project_id: UUID,
    ) -> dict:
        """
        プロジェクト全体の開口部を処理

        Args:
            db: データベースセッション
            project_id: プロジェクトID

        Returns:
            dict: プロジェクト全体の開口処理結果
        """
        # 壁部材を取得
        sql = text("""
            SELECT m.id, m.name, COALESCE(m.depth, 0.18) as thickness
            FROM members m
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :project_id
              AND UPPER(m.type) = 'WAL'
        """)
        result = await db.execute(sql, {"project_id": project_id})
        walls = result.fetchall()

        all_results = []
        total_deduction = 0.0
        all_reasons = []

        for wall in walls:
            result = await OpeningProcessingService.process_openings(
                db, wall.id, wall.thickness, project_id=project_id
            )
            total_deduction += result["total_deduction"]
            all_reasons.extend(result["reasons"])

            if result["openings"]:
                all_results.append({
                    "member_id": str(wall.id),
                    "member_name": wall.name,
                    "openings": result["openings"],
                })

        return {
            "total_deduction": jis_round(total_deduction, 2),
            "members_with_openings": all_results,
            "reasons": all_reasons,
        }

    @staticmethod
    async def log_calculation_reason(
        db: AsyncSession,
        project_id: UUID,
        member_id: UUID,
        calculation_type: str,
        rule_applied: str,
        input_values: dict,
        output_value: float,
        reasoning: str,
    ):
        """
        計算根拠をログに記録

        公共工事の監査対応用。calculation_reasons テーブルは
        models.py の CalculationReason で定義済み。
        """
        import json
        insert_sql = text("""
            INSERT INTO calculation_reasons
            (id, project_id, member_id, calculation_type, rule_applied,
             input_values, output_value, reasoning)
            VALUES
            (gen_random_uuid(), :project_id, :member_id, :calculation_type, :rule_applied,
             CAST(:input_values AS jsonb), :output_value, :reasoning)
        """)
        await db.execute(insert_sql, {
            "project_id": project_id,
            "member_id": member_id,
            "calculation_type": calculation_type,
            "rule_applied": rule_applied,
            "input_values": json.dumps(input_values),
            "output_value": output_value,
            "reasoning": reasoning,
        })

    @staticmethod
    async def update_opening_wkt(
        db: AsyncSession,
        opening_id: UUID,
        wall_geometry_wkt: str,
        wall_base_z: float,
        wall_height: float,
        wall_thickness: float,
        op_width: float,
        op_height: float,
        op_offset_x: float,
        op_offset_z: float,
        op_shape: str | None = None,
        op_diameter: float | None = None,
    ) -> str:
        """
        Openingの3Dジオメトリ(WKT)を計算して更新する
        
        Args:
            wall_geometry_wkt: 壁の2Dフットプリント(Polygon)
            wall_base_z: 壁の下端Z座標
            wall_thickness: 壁厚
            op_offset_x: 壁基準点からの水平オフセット
            op_offset_z: 壁下端からの垂直オフセット
            
        Returns:
            str: 生成されたWKT
        """
        from shapely import wkt
        from shapely.geometry import Polygon, box
        from shapely.affinity import translate, rotate
        import math
        import numpy as np

        try:
            # 1. 壁の基準線と向きを取得
            wall_poly = wkt.loads(wall_geometry_wkt)
            if not isinstance(wall_poly, Polygon):
                logger.warning(f"Wall geometry is not Polygon: {type(wall_poly)}")
                return None

            # 簡易ロジック: 最小矩形の長辺を壁の向きとする
            rect = wall_poly.minimum_rotated_rectangle
            coords = list(rect.exterior.coords)

            # 長辺を探す
            edge_lengths = []
            for i in range(4):
                p1 = np.array(coords[i])
                p2 = np.array(coords[i+1])
                length = np.linalg.norm(p2 - p1)
                edge_lengths.append((length, p1, p2))

            # 最長辺を取得
            edge_lengths.sort(key=lambda x: x[0], reverse=True)
            longest_edge = edge_lengths[0]

            p_start = longest_edge[1]
            p_end = longest_edge[2]

            # ベクトルと角度
            vec = p_end - p_start
            angle_rad = math.atan2(vec[1], vec[0])
            angle_deg = math.degrees(angle_rad)

            # 2. 開口部の基本形状（原点基準の直方体）を作成
            # 厚みは壁厚+少し余裕を持たせる（確実に貫通させるため）
            # Coincident Faces回避のため、大きめのマージンをとる (+1.0m)
            op_depth = wall_thickness + 1.0

            # 底面（XY平面）の矩形を作成 -> 押し出しは後で考えるか、PolyhedralSurfaceを作る
            # ここではシンプルに、"壁のローカル座標系"での位置を計算し、絶対座標へ変換する

            # ローカル座標系での開口中心（あるいは始点）
            # 壁の始点 p_start を基準とする
            # オフセットXは壁の長辺方向

            # 始点: p_start
            # 回転: angle_deg

            # 開口のローカル座標 (WebCAD上の定義に合わせる: 左下基準と仮定)
            # local_x range: [op_offset_x, op_offset_x + op_width]
            # local_y range: [-op_depth/2, op_depth/2] (壁厚中心基準)
            # local_z range: [op_offset_z, op_offset_z + op_height] (壁底面基準)

            # Shapelyは2Dなので、XY平面（Top View）での配置を計算し、Zは別途扱う

            # 開口の2Dフットプリント（ローカル）
            # 壁厚方向の中心を0とする
            #
            # ⚠ 円形開口（S9・2026-08-07）は、面積計算（A式/B式とも COALESCE(area,...)）
            #   では π/4·d² を使うのに、**この3D減算だけ矩形のままだった**（2026-08-11 発見）。
            #   円を外接正方形でくり抜くと控除が約 27% 過大になり、壁の採用値（幾何B）が
            #   その分だけ小さく出る＝請求できるはずの型枠が消える。
            #   実データに円形開口が入る前（檀社長のマンホール投入前）に是正した。
            #
            #   断面は「壁面に空く穴の輪郭」で、押し出し方向は壁厚。ここでは従来どおり
            #   XY 平面のフットプリント（長辺方向 × 壁厚）を Z 方向へ押し出す構造を保つため、
            #   円形は**長辺方向の幅**として直径を使い、下の verts 生成で Z 方向にも
            #   円の輪郭を持たせる（＝円柱を作る）
            is_circle = (op_shape == "circle") and bool(op_diameter)
            span = float(op_diameter) if is_circle else op_width
            rise = float(op_diameter) if is_circle else op_height
            local_box = box(
                op_offset_x,
                -op_depth / 2,
                op_offset_x + span,
                op_depth / 2
            )

            # 絶対座標へ変換
            # 1. 回転
            rotated_box = rotate(local_box, angle_deg, origin=(0, 0), use_radians=False)

            # 2. 平行移動 (p_startへ)
            final_footprint = translate(rotated_box, xoff=p_start[0], yoff=p_start[1])

            # 3. 3D化 (Extrude)
            # ShapelyにはExtrudeがないので、WKT操作でPolyhedralSurfaceを作るか、
            # PostGISの ST_Extrude に頼るか。
            # PythonでWKTを組むのが確実。

            # フットプリントの4点
            fp_coords = list(final_footprint.exterior.coords)[:-1] # 閉じてるので最後を除外
            # fp_coords are (x, y)

            z_bottom = wall_base_z + op_offset_z
            z_top = z_bottom + rise

            # 6面体を作成 (PolyhedralSurface Z)
            # vertices:
            # 0: bottom-0, 1: bottom-1, 2: bottom-2, 3: bottom-3
            # 4: top-0,    5: top-1,    6: top-2,    7: top-3

            verts = []
            for z in [z_bottom, z_top]:
                for x, y in fp_coords:
                    x = round(x, 6)
                    y = round(y, 6)
                    z = round(z, 6)
                    verts.append(f"{x} {y} {z}")

            # 面定義 (Top, Bottom, Front, Back, Left, Right)
            # 頂点インデックス:
            # Bottom: 0-1-2-3-0
            # Top:    4-5-6-7-4
            # Side1:  0-1-5-4-0
            # Side2:  1-2-6-5-1
            # Side3:  2-3-7-6-2
            # Side4:  3-0-4-7-3

            faces = [
                f"(({verts[0]}, {verts[3]}, {verts[2]}, {verts[1]}, {verts[0]}))", # Bottom (Down)
                f"(({verts[4]}, {verts[5]}, {verts[6]}, {verts[7]}, {verts[4]}))", # Top (Up)
                f"(({verts[0]}, {verts[1]}, {verts[5]}, {verts[4]}, {verts[0]}))", # Right (X+)
                f"(({verts[1]}, {verts[2]}, {verts[6]}, {verts[5]}, {verts[1]}))", # Back (Y+)
                f"(({verts[3]}, {verts[7]}, {verts[6]}, {verts[2]}, {verts[3]}))", # Left (X-) -> 3-7-6-2-3
                f"(({verts[3]}, {verts[0]}, {verts[4]}, {verts[7]}, {verts[3]}))"  # Front (Y-) -> 3-0-4-7-3
            ]

            if is_circle:
                # 円柱（壁面に空く丸穴）は **PostGIS に作らせる**（2026-08-11）。
                # 面を手で組むと閉じた立体にならず（SFCGAL が
                # "PolyhedralSurface is invalid: not connected" で拒否）、
                # iterative_3d_diff の減算が失敗して控除が黙って消える＝数量が過大になる。
                # ST_Extrude は妥当な PolyhedralSurface を返すので、
                #   ① XY 平面に円 → Z 方向へ壁厚ぶん押し出す（軸=Z の円柱）
                #   ② RotateX(-90°) で軸を Y 方向へ倒す（円が壁面=XZ 平面に立つ）
                #   ③ 厚みの中心を 0 に合わせる
                #   ④ RotateZ(壁の向き) で壁面へ回し、⑤ 円の中心へ平行移動
                # の順で組む。分割数 32（面積誤差 -0.32%・JIS丸め2桁には出ない）
                r = float(op_diameter) / 2.0
                cz = z_bottom + r
                # 壁の長辺方向へ (op_offset_x + r)、法線方向は 0（厚みの中心）
                cx_abs = p_start[0] + (op_offset_x + r) * math.cos(angle_rad)
                cy_abs = p_start[1] + (op_offset_x + r) * math.sin(angle_rad)
                built = (await db.execute(text("""
                    SELECT ST_AsText(ST_Translate(
                        ST_RotateZ(
                            ST_Translate(
                                ST_RotateX(
                                    ST_Extrude(
                                        ST_Buffer(ST_MakePoint(0, 0), :r, 32),
                                        0, 0, :depth),
                                    -pi()/2),
                                -- 厚み方向を **原点対称** [-depth/2, +depth/2] にする。
                                -- 非対称のままだと下の RotateZ（壁の向きが 180° の時）で
                                -- 符号が反転し、円柱が壁の外へ飛んで減算が空振りする
                                -- （矩形版の local_box が原点対称なのと同じ理由・2026-08-11 実測）
                                0, :half, 0),
                            :ang),
                        :cx, :cy, :cz))
                """), {"r": r, "depth": op_depth,
                       # half の符号は **Python 側**で付ける。SQL に `-:half` と
                       # 書くと、asyncpg の型未指定パラメータで単項マイナスが
                       # 解決できず "operator is not unique: - unknown" になる
                       "half": -op_depth / 2.0,
                       "ang": angle_rad, "cx": cx_abs, "cy": cy_abs,
                       "cz": cz})).scalar()
                if not built:
                    logger.error(
                        f"円形開口 {opening_id} の立体生成に失敗しました。"
                        "矩形として扱うと控除が過大になるため、この開口は形状なしで返します")
                    return None
                wkt_str = built
            else:
                wkt_str = f"POLYHEDRALSURFACE Z ({', '.join(faces)})"
            logger.info(f"Generated WKT for opening {opening_id}: {wkt_str[:50]}...")

            # 2D footprint WKT for frontend rendering
            footprint_wkt = final_footprint.wkt

            # DB更新: 3D geometry + 2D geometry
            await db.execute(text("""
                UPDATE openings
                SET geometry = ST_GeomFromText(:wkt3d, 0),
                    geometry_2d = ST_GeomFromText(:wkt2d, 0)
                WHERE id = :id
            """), {
                "wkt3d": wkt_str,
                "wkt2d": footprint_wkt,
                "id": opening_id
            })

            return wkt_str

        except Exception as e:
            logger.error(f"Failed to generate opening WKT: {e}")
            return None

    @staticmethod
    async def ensure_wkt_for_project(db: AsyncSession, project_id: UUID):
        """プロジェクト内の開口部3D形状（WKT）を必要な分だけ作り直す

        対象は「まだ無い開口」＋「壁の高さが変わって位置がずれた開口」。
        開口の3D形状は壁の絶対Zに貼り付いた実体なので、壁が動いたのに作り直さないと
        壁のソリッドと交差しなくなり、開口控除が黙って消える（数量が過大になる）。
        判定は保存済み形状の下端Zと、今の壁から導く下端Zの突合で行う（1mm 許容）。
        """
        # 壁の下端Z（絶対）= pos_z（階内相対の中心） + floors.elevation − height/2
        # 開口の下端Z（絶対）= 壁の下端Z + offset_z
        expected_bottom_z = (
            "(COALESCE(m.pos_z, 0) + COALESCE(f.elevation, 0)"
            " - COALESCE(m.height, 3.0) / 2.0 + COALESCE(o.offset_z, 0))"
        )
        sql = text(f"""
            SELECT o.id, o.width, o.height, o.offset_x, o.offset_z,
                   o.shape, o.diameter,
                   ST_AsText(m.geometry) as m_geom_wkt,
                   (COALESCE(m.pos_z, 0) + COALESCE(f.elevation, 0)) as m_z,
                   m.height as m_h, m.depth as m_depth
            FROM openings o
            JOIN members m ON o.member_id = m.id
            JOIN floors f ON m.floor_id = f.id
            WHERE f.project_id = :pid
              AND (
                  o.geometry IS NULL
                  OR ABS(ST_ZMin(o.geometry) - {expected_bottom_z}) > 0.001
              )
        """)
        rows = (await db.execute(sql, {"pid": project_id})).fetchall()

        count = 0
        for row in rows:
            # Wall "thickness" (depth in Member)
            thickness = row.m_depth if row.m_depth else 0.2

            # m_z は SQL 側で絶対Zの中心（pos_z + floors.elevation）に直してある。
            # pos_z 自体は階内相対（spatial_queries.py 冒頭の規約）なので、
            # ここで elevation を足さないと開口だけ1階の高さに置かれて壁を貫かない。
            # update_opening_wkt が要求するのは壁の「下端」Zのため h/2 を引いて渡す
            wall_height = row.m_h if row.m_h else 3.0
            wall_base_z = (row.m_z or 0.0) - wall_height / 2.0

            await OpeningProcessingService.update_opening_wkt(
                db, row.id, row.m_geom_wkt, wall_base_z, wall_height, thickness,
                row.width, row.height, row.offset_x, row.offset_z,
                row.shape, row.diameter,
            )
            count += 1

        if count > 0:
            logger.info(f"Generated 3D Geometry for {count} openings.")
            await db.commit()
