"""
仕様書抽出APIエンドポイント

仕様書から型枠仕様を抽出し、マスタデータに登録するAPI
"""

from fastapi import APIRouter, HTTPException, Depends, UploadFile, File
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text
from app.db.database import get_db
from app.services.spec_extractor import SpecificationExtractor
from app.schemas.formwork_schemas import FormworkSpecification
import uuid
import os

router = APIRouter()

@router.get("/specs/types")
async def get_formwork_types():
    """
    型枠仕様のタイプ一覧を取得
    
    Returns:
        型枠タイプと仕上げタイプのリスト
    """
    return {
        "formwork_types": [
            "合板型枠",
            "鋼製型枠",
            "プラスチック型枠",
            "特殊型枠"
        ],
        "finish_types": [
            "普通仕上げ",
            "化粧打放し",
            "特殊仕上げ"
        ]
    }

@router.post("/specs/extract/{project_id}")
async def extract_formwork_specs(
    project_id: str,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db)
):
    """
    仕様書から型枠仕様を抽出
    
    Args:
        project_id: プロジェクトID
        file: アップロードされた仕様書ファイル（PDF/画像）
        
    Returns:
        抽出された型枠仕様
    """
    try:
        # プロジェクトの存在確認
        project_query = text("SELECT id FROM projects WHERE id = :project_id")
        result = await db.execute(project_query, {"project_id": project_id})
        if not result.fetchone():
            raise HTTPException(status_code=404, detail="Project not found")
        
        # 一時ファイルとして保存
        temp_path = f"/tmp/{file.filename}"
        with open(temp_path, "wb") as f:
            content = await file.read()
            f.write(content)
        
        # 仕様書抽出
        extractor = SpecificationExtractor()
        spec = extractor.extract_formwork_specs(temp_path)
        
        # マスタデータに登録
        spec_id = str(uuid.uuid4())
        insert_query = text("""
            INSERT INTO master_specs (
                id, project_id, formwork_type, finish_type, 
                special_notes, confidence
            ) VALUES (
                :id, :project_id, :formwork_type, :finish_type,
                :special_notes, :confidence
            )
            RETURNING id, formwork_type, finish_type, confidence
        """)
        
        result = await db.execute(insert_query, {
            "id": spec_id,
            "project_id": project_id,
            "formwork_type": spec.formwork_type,
            "finish_type": spec.finish_type,
            "special_notes": spec.special_notes,
            "confidence": spec.confidence
        })
        
        await db.commit()
        
        row = result.fetchone()
        
        # 一時ファイル削除
        if os.path.exists(temp_path):
            os.remove(temp_path)
        
        return {
            "spec_id": str(row[0]),
            "formwork_type": row[1],
            "finish_type": row[2],
            "confidence": row[3],
            "message": "仕様書の抽出が完了しました"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ Error extracting specs: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/specs/{project_id}")
async def get_formwork_specs(
    project_id: str,
    db: AsyncSession = Depends(get_db)
):
    """
    プロジェクトの型枠仕様を取得
    
    Args:
        project_id: プロジェクトID
        
    Returns:
        型枠仕様のリスト
    """
    try:
        query = text("""
            SELECT 
                id, formwork_type, finish_type, 
                special_notes, confidence, created_at
            FROM master_specs
            WHERE project_id = :project_id
            ORDER BY created_at DESC
        """)
        
        result = await db.execute(query, {"project_id": project_id})
        specs = result.fetchall()
        
        return {
            "specs": [
                {
                    "id": str(spec[0]),
                    "formwork_type": spec[1],
                    "finish_type": spec[2],
                    "special_notes": spec[3],
                    "confidence": spec[4],
                    "created_at": spec[5].isoformat() if spec[5] else None
                }
                for spec in specs
            ]
        }
        
    except Exception as e:
        print(f"❌ Error fetching specs: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/specs/{spec_id}")
async def delete_formwork_spec(
    spec_id: str,
    db: AsyncSession = Depends(get_db)
):
    """
    型枠仕様を削除
    
    Args:
        spec_id: 仕様ID
        
    Returns:
        削除結果
    """
    try:
        query = text("DELETE FROM master_specs WHERE id = :spec_id")
        await db.execute(query, {"spec_id": spec_id})
        await db.commit()
        
        return {"message": "仕様を削除しました"}
        
    except Exception as e:
        print(f"❌ Error deleting spec: {e}")
        raise HTTPException(status_code=500, detail=str(e))
