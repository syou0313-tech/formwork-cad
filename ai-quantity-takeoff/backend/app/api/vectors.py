"""
ベクター抽出API
PDF図面からベクターデータを抽出し、データベースに保存
"""

from fastapi import APIRouter, HTTPException, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text
from pydantic import BaseModel
from typing import Optional
import uuid
import os
import json

from app.db.database import get_db
from app.services.vector_extractor import VectorExtractor

router = APIRouter()


class VectorExtractionRequest(BaseModel):
    drawing_id: str
    page_num: int = 0
    filter_layers: bool = True


class VectorExtractionResponse(BaseModel):
    drawing_id: str
    vectors_count: int
    message: str


@router.post("/vectors/extract", response_model=VectorExtractionResponse)
async def extract_vectors_from_drawing(
    request: VectorExtractionRequest,
    db: AsyncSession = Depends(get_db)
):
    """
    既存の図面からベクターデータを抽出
    
    Args:
        request: 図面IDとページ番号
        db: データベースセッション
    
    Returns:
        抽出されたベクター数
    """
    try:
        # 図面情報を取得（original_pdf_pathを優先）
        query = text("""
            SELECT storage_path, original_pdf_path 
            FROM drawings 
            WHERE id = :drawing_id
        """)
        result = await db.execute(query, {"drawing_id": request.drawing_id})
        row = result.fetchone()
        
        if not row:
            raise HTTPException(status_code=404, detail="図面が見つかりません")
        
        # original_pdf_pathが存在すればそれを使用、なければstorage_pathを使用（後方互換性）
        pdf_path = row.original_pdf_path if row.original_pdf_path else row.storage_path
        
        # パスが/uploadsで始まる場合は/appプレフィックスを追加
        if pdf_path.startswith('/uploads'):
            pdf_path = f'/app{pdf_path}'
        
        if not os.path.exists(pdf_path):
            raise HTTPException(status_code=404, detail=f"PDFファイルが見つかりません: {pdf_path}")
        
        # ベクター抽出
        extractor = VectorExtractor()
        vectors = extractor.extract_structural_lines(
            pdf_path=pdf_path,
            page_num=request.page_num,
            filter_layers=request.filter_layers
        )
        
        # データベースに保存
        saved_count = 0
        for vector in vectors:
            # ポイント配列をLINESTRING形式に変換
            points_wkt = "LINESTRING(" + ", ".join(
                f"{p[0]} {p[1]}" for p in vector['points']
            ) + ")"
            
            insert_query = text("""
                INSERT INTO design_vectors 
                (id, drawing_id, layer_name, vector_type, stroke_width, color, geom)
                VALUES 
                (:id, :drawing_id, :layer_name, :vector_type, :stroke_width, :color, ST_GeomFromText(:geom, 0))
            """)
            
            await db.execute(insert_query, {
                "id": str(uuid.uuid4()),
                "drawing_id": request.drawing_id,
                "layer_name": vector.get('layer'),
                "vector_type": vector.get('type'),
                "stroke_width": vector.get('stroke_width'),
                "color": json.dumps(vector.get('color')),  # JSON文字列に変換
                "geom": points_wkt
            })
            saved_count += 1
        
        await db.commit()
        
        return VectorExtractionResponse(
            drawing_id=request.drawing_id,
            vectors_count=saved_count,
            message=f"{saved_count}本のベクターを抽出しました"
        )
    
    except HTTPException:
        raise
    except Exception as e:
        await db.rollback()
        print(f"❌ Error extracting vectors: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/vectors/drawing/{drawing_id}")
async def get_vectors_by_drawing(
    drawing_id: str,
    layer_name: Optional[str] = None,
    db: AsyncSession = Depends(get_db)
):
    """
    図面IDに紐づくベクターデータを取得
    
    Args:
        drawing_id: 図面ID
        layer_name: レイヤー名でフィルタリング（オプション）
        db: データベースセッション
    
    Returns:
        ベクターデータのリスト
    """
    try:
        # クエリ構築
        base_query = """
            SELECT 
                id,
                layer_name,
                vector_type,
                stroke_width,
                color,
                ST_AsGeoJSON(geom) as geom_json,
                created_at
            FROM design_vectors
            WHERE drawing_id = :drawing_id
        """
        
        params = {"drawing_id": drawing_id}
        
        if layer_name:
            base_query += " AND layer_name = :layer_name"
            params["layer_name"] = layer_name
        
        base_query += " ORDER BY created_at"
        
        result = await db.execute(text(base_query), params)
        rows = result.fetchall()
        
        vectors = []
        for row in rows:
            vectors.append({
                "id": str(row.id),
                "layer_name": row.layer_name,
                "vector_type": row.vector_type,
                "stroke_width": row.stroke_width,
                "color": row.color,
                "geometry": row.geom_json,
                "created_at": row.created_at.isoformat() if row.created_at else None
            })
        
        return {
            "drawing_id": drawing_id,
            "count": len(vectors),
            "vectors": vectors
        }
    
    except Exception as e:
        print(f"❌ Error getting vectors: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/vectors/drawing/{drawing_id}")
async def delete_vectors_by_drawing(
    drawing_id: str,
    db: AsyncSession = Depends(get_db)
):
    """
    図面に紐づくすべてのベクターデータを削除
    
    Args:
        drawing_id: 図面ID
        db: データベースセッション
    
    Returns:
        削除件数
    """
    try:
        delete_query = text("""
            DELETE FROM design_vectors
            WHERE drawing_id = :drawing_id
        """)
        
        result = await db.execute(delete_query, {"drawing_id": drawing_id})
        await db.commit()
        
        return {
            "drawing_id": drawing_id,
            "deleted_count": result.rowcount,
            "message": f"{result.rowcount}件のベクターを削除しました"
        }
    
    except Exception as e:
        await db.rollback()
        print(f"❌ Error deleting vectors: {e}")
        raise HTTPException(status_code=500, detail=str(e))
