
import logging
import re
import unicodedata
from uuid import UUID
from typing import Dict, Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text

from src.services.ai_vision_service import AIVisionService
from src.services.coordinate_resolver_service import CoordinateResolverService
from src.services.drawing_preprocess_service import DrawingPreprocessService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
from src.db.models import Member, Anchor

logger = logging.getLogger(__name__)


def _num(value, default: float) -> float:
    """Gemini応答の数値フィールドを安全にfloat化する。

    response_schema で nullable 宣言したフィールドは「キーが存在して値が null」が
    正常応答のため、m.get(key, default) では防げず float(None) で取込全体が死ぬ。
    """
    if value is None:
        return float(default)
    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


class ImportPipelineService:
    """
    Import Pipeline — アンカーベース座標系対応

    処理フロー:
    1. AI抽出（図面 → アンカー基準の部材リスト + 建物寸法）
    2. Anchorテーブルに建物寸法を記録
    3. 部材をDBに登録（pickup_order・relative_x/y付き）
    3b. 梁のgrid情報から座標・スパンを解決
    4. 座標解決（アンカー(0,0)基準で絶対座標を算出）
    5. 検証（建物寸法とBounding Boxの整合性チェック）
    6. 積算実行
    """

    @staticmethod
    def _build_grid_coords(building_dims: dict) -> tuple[list[float], list[float]]:
        """grid_spacings から累積座標リストを構築"""
        x_spacings = building_dims.get("grid_spacings_x", [])
        y_spacings = building_dims.get("grid_spacings_y", [])

        x_coords = [0.0]
        for s in x_spacings:
            x_coords.append(x_coords[-1] + float(s))

        y_coords = [0.0]
        for s in y_spacings:
            y_coords.append(y_coords[-1] + float(s))

        return x_coords, y_coords

    @staticmethod
    def _resolve_grid_index(grid_label: str, grid_count: int) -> int | None:
        """通り芯ラベル → インデックス。

        対応形式: 丸数字(①-⑳)・数字・単独アルファベット・
        実図面標準の X1/Y1 形式（全角・区切り記号つき含む。2026-07-28 追加。
        旧実装は X1 形式を解決できず梁スパン計算が無言でスキップされていた）
        """
        if not grid_label:
            return None

        # 丸数字 ①-⑳（NFKC 正規化で数字になる前に原文で判定）
        circled = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
        if grid_label in circled:
            return circled.index(grid_label)

        # 全角（Ｘ１ 等）→ 半角へ正規化
        label = unicodedata.normalize("NFKC", str(grid_label)).strip().upper()

        # X1 / Y1 形式（軸接頭辞 + 番号。X-1 / X 1 の区切りも許容）
        m = re.fullmatch(r"[XY]\s*[-‐－]?\s*(\d+)", label)
        if m:
            return int(m.group(1)) - 1

        # 数字 (1, 2, ...)
        if label.isdigit():
            return int(label) - 1

        # アルファベット (A, B, C, ...)
        if len(label) == 1 and label.isalpha():
            return ord(label) - ord('A')

        return None

    @staticmethod
    def _resolve_beam_geometry(member_data: dict, x_coords: list[float], y_coords: list[float]) -> dict:
        """from_grid/to_grid から梁のスパン・中心座標を計算"""
        from_grid = member_data.get("from_grid")
        to_grid = member_data.get("to_grid")
        direction = member_data.get("direction")

        if not from_grid or not to_grid:
            return member_data

        if direction == "X":
            coords = x_coords
        elif direction == "Y":
            coords = y_coords
        else:
            return member_data

        from_idx = ImportPipelineService._resolve_grid_index(from_grid, len(coords))
        to_idx = ImportPipelineService._resolve_grid_index(to_grid, len(coords))

        if from_idx is None or to_idx is None:
            # 無言スキップにしない: ログ＋要レビュー化（寸法が図面と食い違う源になるため）
            logger.warning(
                f"通り芯ラベルを解決できずスパン計算をスキップ: "
                f"{member_data.get('name')} from={from_grid} to={to_grid}")
            member_data["confidence"] = min(float(member_data.get("confidence") or 0.5), 0.5)
            return member_data
        if from_idx >= len(coords) or to_idx >= len(coords):
            logger.warning(
                f"通り芯番号が座標表の範囲外: {member_data.get('name')} "
                f"from={from_grid}({from_idx}) to={to_grid}({to_idx}) 座標数={len(coords)}")
            member_data["confidence"] = min(float(member_data.get("confidence") or 0.5), 0.5)
            return member_data

        span = abs(coords[to_idx] - coords[from_idx])
        center = (coords[from_idx] + coords[to_idx]) / 2

        if direction == "X":
            member_data["width"] = span
            member_data["_center_x"] = center
        elif direction == "Y":
            member_data["depth"] = span
            member_data["_center_y"] = center

        return member_data

    @staticmethod
    def _normalize_bbox(value) -> list | None:
        """AI の bbox_2d を [x_min, y_min, x_max, y_max]（0.0-1.0）に正規化する。

        壊れた値（要素数違い・数値でない・範囲外・面積0）は保存しない。
        枠が図面のどこかにズレて出るくらいなら「出所なし」の方が誠実
        （間違った位置に赤枠を出すと、検算する人間を逆に欺く）。
        """
        if not isinstance(value, (list, tuple)) or len(value) != 4:
            return None
        try:
            nums = [float(v) for v in value]
        except (TypeError, ValueError):
            return None
        if any(n != n or n < -0.05 or n > 1.05 for n in nums):  # NaN・明らかな範囲外
            return None
        x0, y0, x1, y1 = nums
        # 逆転して返ってくることがあるため昇順に整える
        x0, x1 = min(x0, x1), max(x0, x1)
        y0, y1 = min(y0, y1), max(y0, y1)
        if (x1 - x0) <= 0 or (y1 - y0) <= 0:
            return None
        clamp = lambda n: max(0.0, min(1.0, n))  # noqa: E731
        return [clamp(x0), clamp(y0), clamp(x1), clamp(y1)]

    @staticmethod
    async def run_import_pipeline(
        db: AsyncSession,
        project_id: UUID,
        image_data: bytes,
        floor_id: UUID,
        use_mock: bool = False,
        page: int = 1,
        mode: str = "replace",
        drawing_id: UUID | None = None,
    ) -> Dict[str, Any]:
        """アンカーベース・インポートパイプラインを実行

        page: PDF の場合に解析対象とするページ番号（1始まり・既定1ページ目）。
              202頁級の大型 PDF でも指定ページだけを画像化する
        drawing_id: 保管済み図面から取り込んだ場合の図面ID。部材の出所として記録し、
              内訳書の数量を図面上で検算できるようにする（3-3 視覚トレーサビリティ）。
              都度アップロード（保管しない）の場合は None ＝出所を辿れない
        """
        logger.info(f"Starting Anchor-Based Import Pipeline for Project {project_id} (page={page})")

        # APIキーの解決: project → organization の登録キー（管理画面でDB登録）を優先。
        # 未登録なら GeminiService が環境変数へフォールバックする（mock 時は不要）
        api_key = None
        if not use_mock:
            from src.services.settings_service import SettingsService
            org_row = (await db.execute(
                text("SELECT organization_id FROM projects WHERE id = :pid"),
                {"pid": str(project_id)},
            )).first()
            if org_row:
                api_key = await SettingsService.get_gemini_api_key(db, org_row[0])

        ai_service = AIVisionService(api_key=api_key)

        # 1. AI抽出
        if use_mock:
            logger.info("Using AI Vision Mock Data")
            extraction_result = ai_service.mock_extraction()
        else:
            # 前処理: PDF→指定ページの PNG 化／画像→実体 MIME 判定
            # （旧実装は PDF の生バイトを image/png として Gemini へ送り壊れていた）
            try:
                image_bytes, mime_type, meta = DrawingPreprocessService.prepare_image(
                    image_data, page=page
                )
            except ValueError as e:
                return {"status": "FAILED", "step": "PREPROCESS", "error": str(e)}

            logger.info(f"Calling Real AI Vision Service ({mime_type}, {meta})")
            extraction_result = await ai_service.extract_anchor_layout(
                image_bytes, project_id, mime_type=mime_type
            )

        if not extraction_result.get("success"):
            return {"status": "FAILED", "step": "AI_VISION", "error": extraction_result.get("error")}

        members_data = extraction_result.get("members", [])
        building_dims = extraction_result.get("building_dimensions", {})
        logger.info(f"AI extracted {len(members_data)} members, building: {building_dims}")

        # 1b. 符号表（断面リスト読み取り結果）で寸法を引当てる（2段階読み取りの第2段）。
        # 伏図には符号のみで断面寸法が載らないのが実図面の標準のため、
        # 事前に読み込んだ member_schedules の寸法を符号（name）で確定させる
        from src.services.member_schedule_service import MemberScheduleService
        members_data, schedule_matched = await MemberScheduleService.apply_to_members(
            db, project_id, members_data)

        try:
            # 2. Anchorテーブルに建物寸法を記録
            await db.execute(
                text("DELETE FROM anchors WHERE project_id = :pid"),
                {"pid": project_id}
            )

            if building_dims.get("width"):
                db.add(Anchor(
                    project_id=project_id,
                    type="WIDTH",
                    start_x=0.0, start_y=0.0,
                    end_x=building_dims["width"], end_y=0.0,
                    length=building_dims["width"],
                    original_length=building_dims["width"],
                    confidence=1.0
                ))

            if building_dims.get("depth"):
                db.add(Anchor(
                    project_id=project_id,
                    type="DEPTH",
                    start_x=0.0, start_y=0.0,
                    end_x=0.0, end_y=building_dims["depth"],
                    length=building_dims["depth"],
                    original_length=building_dims["depth"],
                    confidence=1.0
                ))

            # 3. 部材をDBに登録
            # mode="replace": 未確定部材を置き換える（ロック済み・承認済みは保持）。
            #   破壊操作のため直前に自動スナップショットを必須で取る（失敗したら取込を中止）。
            # mode="append": 既存部材を消さず追記する（複数ページから1つの階を合成する用途）
            if mode == "replace":
                from src.db.models import Snapshot
                from src.services.snapshot_service import SnapshotService
                snapshot_data = await SnapshotService.build_project_data(db, project_id)
                db.add(Snapshot(
                    project_id=project_id,
                    name="自動保存 (AI取込前)",
                    description=f"AI取込（置き換え・page {page}）実行前の自動保存",
                    data=snapshot_data,
                ))
                await db.flush()

                await db.execute(
                    text("""
                        DELETE FROM members
                        WHERE floor_id = :fid
                          AND COALESCE(is_locked, false) = false
                          AND COALESCE(is_confirmed, false) = false
                    """),
                    {"fid": floor_id}
                )
                logger.info(f"Cleared unconfirmed members for floor {floor_id} (locked/confirmed preserved)")
            else:
                logger.info(f"Append mode: floor {floor_id} の既存部材は保持して追記")

            # 3b. grid座標テーブルを構築（梁のスパン計算に使用）
            x_coords, y_coords = ImportPipelineService._build_grid_coords(building_dims)
            logger.info(f"Grid coords: X={x_coords}, Y={y_coords}")

            new_members = []
            for m in members_data:
                # 梁系(GIR/BEM/FGB)でfrom_grid/to_gridがあれば座標・スパンを解決
                if m.get("type") in ("GIR", "BEM", "FGB") and m.get("from_grid"):
                    m = ImportPipelineService._resolve_beam_geometry(m, x_coords, y_coords)

                _w = _num(m.get("width"), 0.0)
                _d = _num(m.get("depth"), 0.0)
                _h = _num(m.get("height"), 3.0)
                _conf = _num(m.get("confidence"), 0.5)

                new_member = Member(
                    floor_id=floor_id,
                    type=m.get("type", "OTH"),
                    name=m.get("name", "Unknown"),
                    # スキーマで nullable 宣言済みのため null は正常応答。float(None) で
                    # 取込全体が死なないよう _num で防御する
                    width=_w,
                    depth=_d,
                    height=_h,
                    is_anchor=bool(m.get("is_anchor") or False),
                    relative_x=_num(m.get("relative_x"), 0.0),
                    relative_y=_num(m.get("relative_y"), 0.0),
                    pickup_order=m.get("pickup_order"),
                    # 確信度なし＝「AIが自信を示していない」。1.0既定はレビュー網から
                    # 抜ける逆転バグのため、要レビュー側(0.5)に倒す
                    confidence_score=_conf,
                    pos_x=_num(m.get("_center_x"), 0.0),
                    pos_y=_num(m.get("_center_y"), 0.0),
                    pos_z=_num(m.get("pos_z"), 0.0),
                    # 図面出所（3-3 視覚トレーサビリティ）。
                    # 人間が寸法を直しても ai_extracted は取込時の値のまま残すため、
                    # 「AIは何と読み、人はどう直したか」が後から並べて見られる
                    source_drawing_id=drawing_id,
                    source_page=page,
                    source_bbox=ImportPipelineService._normalize_bbox(m.get("bbox_2d")),
                    ai_extracted={
                        "width": _w, "depth": _d, "height": _h,
                        "confidence": _conf,
                        "name": m.get("name"),
                        "type": m.get("type"),
                        # 符号表（断面リスト）で寸法を確定した場合はその符号を残す。
                        # 「この寸法は伏図でなく断面リスト由来」が照合時に分かる
                        "schedule_symbol": m.get("_schedule_symbol"),
                    },
                )
                db.add(new_member)
                new_members.append(new_member)

            await db.flush()
            logger.info(f"Inserted {len(new_members)} members to DB")
            await db.commit()

            # 4. 座標解決
            logger.info("Resolving coordinates from anchor...")
            resolved_count = await CoordinateResolverService.resolve_coordinates(db, project_id)
            logger.info(f"Resolved {resolved_count} members")

            # 5. 検証
            validation = await CoordinateResolverService.validate_total_length(db, project_id)
            if validation.get("status") == "WARNING":
                logger.warning(f"Dimension validation warning: {validation.get('message')}")

            # 6. 積算実行
            logger.info("Running Spatial Calculation...")
            calc_result = await SpatialCalculationServiceV2.run_full_pipeline(db, project_id)

            return {
                "status": "SUCCESS",
                "extracted_count": len(members_data),
                "schedule_matched": schedule_matched,
                "building_dimensions": building_dims,
                "resolved_count": resolved_count,
                "dimension_validation": validation,
                "calculation_result": calc_result
            }

        except Exception as e:
            logger.exception(f"Pipeline failed: {e}")
            await db.rollback()
            return {"status": "FAILED", "step": "PIPELINE_EXEC", "error": str(e)}
