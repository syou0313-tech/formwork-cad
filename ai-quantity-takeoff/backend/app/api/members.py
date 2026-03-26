"""
部材手動入力API

AI解析に依存せず、積算士が直接部材データを入力するためのAPIエンドポイント。
"""

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List
import csv
import io
from datetime import datetime
import uuid

from app.db.database import get_db
from app.schemas.member_schemas import (
    ManualMemberInput,
    ManualMemberResponse,
    CSVImportResponse,
    MemberType
)
# from app.services.formwork_calculator import FormworkQuantityCalculator
from app.schemas.base_schemas import FormworkSettings

router = APIRouter(prefix="/api/projects", tags=["manual-input"])


# Simple formwork calculation functions
def calculate_column_formwork(width: float, depth: float, height: float) -> float:
    """柱の型枠面積を計算 (m²)"""
    return 2 * (width + depth) * height


def calculate_beam_formwork(width: float, depth: float, length: float) -> float:
    """梁の型枠面積を計算 (m²)"""
    return (2 * depth + width) * length


def calculate_wall_formwork(length: float, height: float) -> float:
    """壁の型枠面積を計算 (m²)"""
    return 2 * length * height


def calculate_slab_formwork(width: float, length: float) -> float:
    """スラブの型枠面積を計算 (m²)"""
    return width * length


@router.post("/{project_id}/members/manual", response_model=ManualMemberResponse)
async def create_manual_member(
    project_id: str,
    member_input: ManualMemberInput,
    db: AsyncSession = Depends(get_db)
):
    """
    手動で部材を入力
    
    Args:
        project_id: プロジェクトID
        member_input: 部材入力データ
        db: データベースセッション
    
    Returns:
        作成された部材情報
    """
    try:
        # 部材IDを生成
        member_id = str(uuid.uuid4())
        
        # 部材タイプに応じた処理
        if member_input.member_type == MemberType.COLUMN:
            if not member_input.column_dimensions:
                raise HTTPException(status_code=400, detail="柱の寸法が必要です")
            
            dims = member_input.column_dimensions
            
            # 型枠面積を計算
            formwork_area = calculate_column_formwork(
                width=dims.width / 1000,  # mm → m
                depth=dims.depth / 1000,
                height=dims.height / 1000
            )
            
            # データベースに保存
            from app.db.models import SpatialColumn
            column = SpatialColumn(
                id=member_id,
                project_id=project_id,
                width=dims.width / 1000,
                depth=dims.depth / 1000,
                height=dims.height / 1000,
                x=member_input.position.x / 1000,
                y=member_input.position.y / 1000,
                layer=member_input.layer,
                formwork_area=formwork_area
            )
            db.add(column)
            
        elif member_input.member_type == MemberType.BEAM:
            if not member_input.beam_dimensions:
                raise HTTPException(status_code=400, detail="梁の寸法が必要です")
            
            dims = member_input.beam_dimensions
            
            # 型枠面積を計算
            formwork_area = calculate_beam_formwork(
                width=dims.width / 1000,
                depth=dims.depth / 1000,
                length=dims.length / 1000
            )
            
            # データベースに保存
            from app.db.models import SpatialBeam
            beam = SpatialBeam(
                id=member_id,
                project_id=project_id,
                width=dims.width / 1000,
                depth=dims.depth / 1000,
                length=dims.length / 1000,
                x=member_input.position.x / 1000,
                y=member_input.position.y / 1000,
                layer=member_input.layer,
                formwork_area=formwork_area
            )
            db.add(beam)
            
        elif member_input.member_type == MemberType.WALL:
            if not member_input.wall_dimensions:
                raise HTTPException(status_code=400, detail="壁の寸法が必要です")
            
            dims = member_input.wall_dimensions
            
            # 型枠面積を計算
            formwork_area = calculate_wall_formwork(
                length=dims.length / 1000,
                height=dims.height / 1000
            )
            
            # データベースに保存
            from app.db.models import SpatialWall
            wall = SpatialWall(
                id=member_id,
                project_id=project_id,
                length=dims.length / 1000,
                height=dims.height / 1000,
                thickness=dims.thickness / 1000,
                x=member_input.position.x / 1000,
                y=member_input.position.y / 1000,
                layer=member_input.layer,
                formwork_area=formwork_area
            )
            db.add(wall)
            
        elif member_input.member_type == MemberType.SLAB:
            if not member_input.slab_dimensions:
                raise HTTPException(status_code=400, detail="スラブの寸法が必要です")
            
            dims = member_input.slab_dimensions
            
            # 型枠面積を計算
            formwork_area = calculate_slab_formwork(
                width=dims.width / 1000,
                length=dims.length / 1000
            )
            
            # データベースに保存
            from app.db.models import SpatialSlab
            slab = SpatialSlab(
                id=member_id,
                project_id=project_id,
                width=dims.width / 1000,
                length=dims.length / 1000,
                thickness=dims.thickness / 1000,
                x=member_input.position.x / 1000,
                y=member_input.position.y / 1000,
                layer=member_input.layer,
                formwork_area=formwork_area
            )
            db.add(slab)
        
        await db.commit()
        
        return ManualMemberResponse(
            id=member_id,
            member_type=member_input.member_type,
            position=member_input.position,
            layer=member_input.layer,
            formwork_area=formwork_area,
            created_at=datetime.now().isoformat()
        )
        
    except Exception as e:
        await db.rollback()
        raise HTTPException(status_code=500, detail=f"部材の作成に失敗しました: {str(e)}")


@router.post("/{project_id}/members/import-csv", response_model=CSVImportResponse)
async def import_members_from_csv(
    project_id: str,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db)
):
    """
    CSVファイルから部材を一括インポート
    
    CSVフォーマット:
    部材タイプ,幅,奥行/せい,高さ/長さ,厚さ,X座標,Y座標,レイヤー
    柱,300,300,3000,,1000,2000,構造
    梁,300,600,5000,,2000,3000,構造
    壁,,,3000,150,3000,4000,構造
    スラブ,5000,4000,,150,4000,5000,構造
    
    Args:
        project_id: プロジェクトID
        file: CSVファイル
        db: データベースセッション
    
    Returns:
        インポート結果
    """
    try:
        # CSVファイルを読み込み
        contents = await file.read()
        csv_text = contents.decode('utf-8-sig')  # BOM付きUTF-8に対応
        csv_reader = csv.DictReader(io.StringIO(csv_text))
        
        total_rows = 0
        success_count = 0
        error_count = 0
        errors = []
        created_members = []
        
        for row_num, row in enumerate(csv_reader, start=2):  # ヘッダー行を除く
            total_rows += 1
            
            try:
                # 部材タイプを判定
                member_type_str = row.get('部材タイプ', '').strip()
                member_type_map = {
                    '柱': MemberType.COLUMN,
                    '梁': MemberType.BEAM,
                    '壁': MemberType.WALL,
                    'スラブ': MemberType.SLAB
                }
                
                if member_type_str not in member_type_map:
                    raise ValueError(f"不明な部材タイプ: {member_type_str}")
                
                member_type = member_type_map[member_type_str]
                
                # 座標を取得
                x = float(row.get('X座標', 0))
                y = float(row.get('Y座標', 0))
                layer = row.get('レイヤー', 'default').strip()
                
                # 部材タイプに応じた寸法を取得
                if member_type == MemberType.COLUMN:
                    member_input = ManualMemberInput(
                        member_type=member_type,
                        position={"x": x, "y": y},
                        layer=layer,
                        column_dimensions={
                            "width": float(row.get('幅', 0)),
                            "depth": float(row.get('奥行/せい', 0)),
                            "height": float(row.get('高さ/長さ', 0))
                        }
                    )
                elif member_type == MemberType.BEAM:
                    member_input = ManualMemberInput(
                        member_type=member_type,
                        position={"x": x, "y": y},
                        layer=layer,
                        beam_dimensions={
                            "width": float(row.get('幅', 0)),
                            "depth": float(row.get('奥行/せい', 0)),
                            "length": float(row.get('高さ/長さ', 0))
                        }
                    )
                elif member_type == MemberType.WALL:
                    member_input = ManualMemberInput(
                        member_type=member_type,
                        position={"x": x, "y": y},
                        layer=layer,
                        wall_dimensions={
                            "length": float(row.get('高さ/長さ', 0)),
                            "height": float(row.get('幅', 3000)),  # デフォルト3m
                            "thickness": float(row.get('厚さ', 0))
                        }
                    )
                elif member_type == MemberType.SLAB:
                    member_input = ManualMemberInput(
                        member_type=member_type,
                        position={"x": x, "y": y},
                        layer=layer,
                        slab_dimensions={
                            "width": float(row.get('幅', 0)),
                            "length": float(row.get('奥行/せい', 0)),
                            "thickness": float(row.get('厚さ', 0))
                        }
                    )
                
                # 部材を作成
                member = await create_manual_member(project_id, member_input, db)
                created_members.append(member)
                success_count += 1
                
            except Exception as e:
                error_count += 1
                errors.append(f"行{row_num}: {str(e)}")
        
        return CSVImportResponse(
            total_rows=total_rows,
            success_count=success_count,
            error_count=error_count,
            errors=errors,
            created_members=created_members
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"CSVインポートに失敗しました: {str(e)}")
