from fastapi import APIRouter, HTTPException, Depends, File, UploadFile
from pydantic import BaseModel
from typing import Dict, Any, Optional, List
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text
from app.api.deps import get_db
from app.db.models import ProjectCreate, ProjectResponse
import uuid
import os
import shutil
import json

router = APIRouter()

@router.get("/", response_model=List[ProjectResponse])
async def list_projects(db: AsyncSession = Depends(get_db)):
    """List all projects with their thumbnails."""
    query = text("""
        SELECT 
            p.id, 
            p.name, 
            p.description, 
            p.created_at,
            p.updated_at,
            (
                SELECT a.data->>'image' 
                FROM drawings d
                LEFT JOIN annotations a ON a.drawing_id = d.id AND a.type = 'thumbnail'
                WHERE d.project_id = p.id
                ORDER BY a.created_at DESC
                LIMIT 1
            ) as thumbnail
        FROM projects p
        ORDER BY p.created_at DESC
    """)
    
    result = await db.execute(query)
    rows = result.fetchall()
    
    return [
        {
            "id": str(row[0]),
            "name": row[1],
            "description": row[2],
            "created_at": row[3],
            "updated_at": row[4],
            "thumbnail": row[5]
        }
        for row in rows
    ]

@router.post("/", response_model=ProjectResponse)
async def create_project(project: ProjectCreate, db: AsyncSession = Depends(get_db)):
    """Create a new project."""
    try:
        
        project_id = str(uuid.uuid4())
        query = text("""
            INSERT INTO projects (id, name, description)
            VALUES (:id, :name, :description)
            RETURNING id, name, description, created_at, updated_at
        """)
        
        result = await db.execute(
            query,
            {"id": project_id, "name": project.name, "description": project.description}
        )
        row = result.fetchone()
        
        if not row:
            raise HTTPException(status_code=500, detail="Failed to create project")
        
        # AsyncSessionは自動的にコミットされる（get_db内で）
        
        return {
            "id": str(row[0]),
            "name": row[1],
            "description": row[2],
            "created_at": row[3],
            "updated_at": row[4],
            "thumbnail": None
        }
    
    except Exception as e:
        print(f"❌ Error creating project: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/{project_id}/drawings")
async def upload_drawing(
    project_id: str,
    file: UploadFile = File(...),
    db = Depends(get_db)
):
    """Upload a drawing file for a project."""
    try:
        # 1. Check if project exists
        db.execute("SELECT id FROM projects WHERE id = %s", (project_id,))
        project = db.fetchone()
        
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        # 2. Create upload directory if it doesn't exist
        upload_dir = os.getenv("UPLOAD_DIR", "/app/uploads")
        project_upload_dir = os.path.join(upload_dir, project_id)
        os.makedirs(project_upload_dir, exist_ok=True)
        
        # 3. Save file to local storage
        file_path = os.path.join(project_upload_dir, file.filename)
        with open(file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
        
        # 4. Create drawing record in database
        drawing_id = str(uuid.uuid4())
        db.execute(
            """
            INSERT INTO drawings (id, project_id, filename, storage_path)
            VALUES (%s, %s, %s, %s)
            RETURNING id, filename, storage_path, created_at
            """,
            (drawing_id, project_id, file.filename, file_path)
        )
        result = db.fetchone()
        
        if not result:
            raise HTTPException(status_code=500, detail="Failed to create drawing record")
        
        return {
            "id": str(result['id']),
            "filename": result['filename'],
            "storage_path": result['storage_path'],
            "created_at": result['created_at']
        }
    
    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ Error uploading drawing: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))

class CADData(BaseModel):
    data: Dict[str, Any]
    thumbnail: Optional[str] = None  # Base64 data URL

class AnnotationSaveRequest(BaseModel):
    project_id: str
    annotations: List[Dict[str, Any]]

@router.get("/{project_id}", response_model=ProjectResponse)
async def get_project(project_id: str, db: AsyncSession = Depends(get_db)):
    """Get a project by ID."""
    
    query = text("""
        SELECT 
            p.id, 
            p.name, 
            p.description, 
            p.created_at,
            p.updated_at,
            p.settings,
            (
                SELECT a.data->>'image' 
                FROM drawings d
                LEFT JOIN annotations a ON a.drawing_id = d.id AND a.type = 'thumbnail'
                WHERE d.project_id = p.id
                ORDER BY a.created_at DESC
                LIMIT 1
            ) as thumbnail
        FROM projects p
        WHERE p.id = :id
    """)
    
    result = await db.execute(query, {"id": project_id})
    row = result.fetchone()
    
    if not row:
        raise HTTPException(status_code=404, detail="Project not found")
        
    return {
        "id": str(row[0]),
        "name": row[1],
        "description": row[2],
        "created_at": row[3],
        "updated_at": row[4],
        "settings": row[5] if row[5] else {},
        "thumbnail": row[6]
    }

class ProjectSettingsUpdate(BaseModel):
    settings: Dict[str, Any]

@router.patch("/{project_id}/settings")
async def update_project_settings(
    project_id: str, 
    payload: ProjectSettingsUpdate, 
    db: AsyncSession = Depends(get_db)
):
    """Update project settings (e.g. MLIT compliance settings)."""
    
    # Check if project exists
    check_query = text("SELECT id FROM projects WHERE id = :id")
    result = await db.execute(check_query, {"id": project_id})
    if not result.fetchone():
        raise HTTPException(status_code=404, detail="Project not found")

    # Update settings
    query = text("""
        UPDATE projects 
        SET settings = :settings, updated_at = NOW()
        WHERE id = :id
    """)
    
    await db.execute(query, {"settings": json.dumps(payload.settings), "id": project_id})
    await db.commit()
    
    return {"status": "success", "message": "Settings updated"}

@router.post("/{project_id}/cad-data")
async def save_cad_data(project_id: str, payload: CADData, db = Depends(get_db)):
    """Save CAD data to database."""
    
    try:
        # 1. Check if project exists
        project_query = text("SELECT id FROM projects WHERE id = :id")
        result = await db.execute(project_query, {"id": project_id})
        project = result.fetchone()
        
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        
        # 2. Get or create default drawing
        drawing_query = text("SELECT id FROM drawings WHERE project_id = :project_id AND filename = :filename")
        result = await db.execute(drawing_query, {"project_id": project_id, "filename": 'default_drawing'})
        drawing = result.fetchone()
        
        if drawing:
            drawing_id = drawing[0]
        else:
            drawing_id = str(uuid.uuid4())
            insert_drawing = text("""
                INSERT INTO drawings (id, project_id, filename, storage_path)
                VALUES (:id, :project_id, :filename, :storage_path)
            """)
            await db.execute(insert_drawing, {
                "id": drawing_id,
                "project_id": project_id,
                "filename": 'default_drawing',
                "storage_path": 'none'
            })
        
        # 3. Save or update fabric_json annotation
        annotation_query = text("SELECT id FROM annotations WHERE drawing_id = :drawing_id AND type = :type")
        result = await db.execute(annotation_query, {"drawing_id": drawing_id, "type": 'fabric_json'})
        annotation = result.fetchone()
        
        if annotation:
            # Update existing
            update_anno = text("""
                UPDATE annotations 
                SET data = :data, layer_name = :layer_name
                WHERE id = :id
            """)
            await db.execute(update_anno, {
                "data": json.dumps(payload.data),
                "layer_name": 'all',
                "id": annotation[0]
            })
        else:
            # Insert new
            insert_anno = text("""
                INSERT INTO annotations (id, drawing_id, type, data, layer_name)
                VALUES (:id, :drawing_id, :type, :data, :layer_name)
            """)
            await db.execute(insert_anno, {
                "id": str(uuid.uuid4()),
                "drawing_id": drawing_id,
                "type": 'fabric_json',
                "data": json.dumps(payload.data),
                "layer_name": 'all'
            })
        
        # 4. Save thumbnail if provided
        if payload.thumbnail:
            result = await db.execute(annotation_query, {"drawing_id": drawing_id, "type": 'thumbnail'})
            thumb_annotation = result.fetchone()
            
            thumb_data = json.dumps({'image': payload.thumbnail})
            
            if thumb_annotation:
                # Update existing
                update_thumb = text("UPDATE annotations SET data = :data WHERE id = :id")
                await db.execute(update_thumb, {"data": thumb_data, "id": thumb_annotation[0]})
            else:
                # Insert new
                insert_anno = text("""
                    INSERT INTO annotations (id, drawing_id, type, data, layer_name)
                    VALUES (:id, :drawing_id, :type, :data, :layer_name)
                """)
                await db.execute(insert_anno, {
                    "id": str(uuid.uuid4()),
                    "drawing_id": drawing_id,
                    "type": 'thumbnail',
                    "data": thumb_data,
                    "layer_name": 'system'
                })
        
        await db.commit()
        return {"status": "success", "message": "CAD data saved to DB"}
    
    except HTTPException:
        raise
    except Exception as e:
        print(f"❌ Error saving to DB: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/{project_id}/cad-data")
async def load_cad_data(project_id: str, db = Depends(get_db)):
    """Load CAD data from database."""
    try:
        # 1. Get drawing
        drawing_query = text("SELECT id FROM drawings WHERE project_id = :project_id AND filename = :filename")
        result = await db.execute(drawing_query, {"project_id": project_id, "filename": 'default_drawing'})
        drawing = result.fetchone()
        
        if not drawing:
            return {"data": None}
        
        drawing_id = drawing[0]
        
        # 2. Get fabric_json annotation
        annotation_query = text("SELECT data FROM annotations WHERE drawing_id = :drawing_id AND type = :type")
        result = await db.execute(annotation_query, {"drawing_id": drawing_id, "type": 'fabric_json'})
        annotation = result.fetchone()
        
        if annotation:
            return {"data": annotation[0]}
        else:
            return {"data": None}
    
    except Exception as e:
        print(f"Error loading CAD data: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/annotations/save")
async def save_annotations_list(payload: AnnotationSaveRequest, db = Depends(get_db)):
    """
    Save simplified annotations list (from page.tsx).
    This is separate from the detailed Fabric JSON (CAD data).
    """
    try:
        # Check project
        db.execute("SELECT id FROM projects WHERE id = %s", (payload.project_id,))
        if not db.fetchone():
            raise HTTPException(status_code=404, detail="Project not found")

        # Get or create default drawing logic (reused from save_cad_data logic essentially)
        # For simplicity, we attach to 'default_drawing'
        db.execute(
            "SELECT id FROM drawings WHERE project_id = %s AND filename = %s",
            (payload.project_id, 'default_drawing')
        )
        drawing = db.fetchone()
        
        drawing_id = None
        if drawing:
            drawing_id = drawing['id']
        else:
            drawing_id = str(uuid.uuid4())
            db.execute(
                "INSERT INTO drawings (id, project_id, filename, storage_path) VALUES (%s, %s, %s, %s)",
                (drawing_id, payload.project_id, 'default_drawing', 'none')
            )

        # Save as type 'annotations_list'
        db.execute(
            "SELECT id FROM annotations WHERE drawing_id = %s AND type = %s",
            (drawing_id, 'annotations_list')
        )
        existing = db.fetchone()
        
        data_json = json.dumps(payload.annotations)
        
        if existing:
            db.execute(
                "UPDATE annotations SET data = %s WHERE id = %s",
                (data_json, existing['id'])
            )
        else:
            db.execute(
                "INSERT INTO annotations (id, drawing_id, type, data, layer_name) VALUES (%s, %s, %s, %s, %s)",
                (str(uuid.uuid4()), drawing_id, 'annotations_list', data_json, 'system')
            )
            
        return {"status": "success", "message": "Annotations saved"}

    except Exception as e:
        print(f"Error saving annotations: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.post("/{project_id}/drawings/batch-upload")
async def batch_upload_drawings(
    project_id: str,
    files: List[UploadFile] = File(...),
    db = Depends(get_db)
):
    """
    複数の図面を一括アップロード・AI検出パイプライン実行
    
    【AI意思決定の透明化】
    すべてのAI判断を`ai_decision_log`テーブルに記録します。
    
    Args:
        project_id: プロジェクトID
        files: アップロードするPDF/画像ファイルのリスト
        
    Returns:
        AI検出パイプラインの実行結果
    """
    try:
        from app.services.ai_detection_pipeline import get_ai_detection_pipeline
        from app.services.ai_decision_logger import AIDecisionLogger
        from pdf2image import convert_from_path
        from sqlalchemy import text
        import os
        import shutil
        
        # モックモードチェック
        use_mock = os.getenv("USE_MOCK_AI", "false").lower() == "true"
        
        # AI意思決定ロガー初期化
        logger = AIDecisionLogger(db)
        
        upload_dir = os.getenv("UPLOAD_DIR", "/app/uploads")
        os.makedirs(upload_dir, exist_ok=True)
        
        print(f"📥 [BATCH UPLOAD] {len(files)}件のファイルを処理開始")
        print(f"🎭 [MODE] {'MOCK' if use_mock else 'PRODUCTION'}")
        
        all_drawing_ids = []
        
        # 各ファイルを処理
        for i, file in enumerate(files, 1):
            print(f"   処理中 ({i}/{len(files)}): {file.filename}")
            
            # 一時保存
            file_path = f"/tmp/{file.filename}"
            with open(file_path, "wb") as f:
                content = await file.read()
                f.write(content)
            
            # PDFの場合、全ページを抽出
            if file.filename.lower().endswith('.pdf'):
                print(f"   📄 PDFファイル検出: 全ページを抽出中...")
                try:
                    if use_mock:
                        images = convert_from_path(file_path, dpi=72)
                    else:
                        images = convert_from_path(file_path, dpi=300)
                    
                    print(f"   📄 {len(images)}ページを検出")
                    
                    # 元のPDFファイルを永続化
                    pdf_filename = file.filename
                    permanent_pdf_path = os.path.join(upload_dir, "pdfs", pdf_filename)
                    os.makedirs(os.path.dirname(permanent_pdf_path), exist_ok=True)
                    shutil.copy(file_path, permanent_pdf_path)
                    pdf_storage_path = f"/uploads/pdfs/{pdf_filename}"
                    print(f"   📄 元のPDFを保存: {pdf_storage_path}")
                    
                    # 各ページを保存
                    for page_num, image in enumerate(images):
                        base_filename = os.path.splitext(file.filename)[0]
                        png_filename = f"{base_filename}_page{page_num}.png"
                        permanent_path = os.path.join(upload_dir, png_filename)
                        image.save(permanent_path, 'PNG')
                        
                        # データベースに保存
                        drawing_id = str(uuid.uuid4())
                        storage_path = f"/uploads/{png_filename}"
                        
                        insert_query = text("""
                            INSERT INTO drawings (id, project_id, filename, storage_path, original_pdf_path)
                            VALUES (:id, :project_id, :filename, :storage_path, :original_pdf_path)
                        """)
                        await db.execute(insert_query, {
                            "id": drawing_id,
                            "project_id": project_id,
                            "filename": png_filename,
                            "storage_path": storage_path,
                            "original_pdf_path": pdf_storage_path
                        })
                        
                        all_drawing_ids.append(drawing_id)
                        print(f"      💾 DB保存完了: {png_filename}")
                    
                    await db.commit()
                    
                except Exception as e:
                    print(f"   ❌ PDF処理エラー: {e}")
                    import traceback
                    traceback.print_exc()
            else:
                # 画像ファイルの場合
                permanent_path = os.path.join(upload_dir, file.filename)
                shutil.copy(file_path, permanent_path)
                
                # データベースに保存
                drawing_id = str(uuid.uuid4())
                storage_path = f"/uploads/{file.filename}"
                
                insert_query = text("""
                    INSERT INTO drawings (id, project_id, filename, storage_path)
                    VALUES (:id, :project_id, :filename, :storage_path)
                """)
                await db.execute(insert_query, {
                    "id": drawing_id,
                    "project_id": project_id,
                    "filename": file.filename,
                    "storage_path": storage_path
                })
                await db.commit()
                
                all_drawing_ids.append(drawing_id)
                print(f"   ✅ 完了: {file.filename}")
            
            # 一時ファイル削除
            if os.path.exists(file_path):
                os.remove(file_path)
        
        print(f"\n🤖 [AI DETECTION PIPELINE] 実行開始")
        
        # AIDetectionPipeline実行
        pipeline = get_ai_detection_pipeline(use_ai=not use_mock)
        
        # 画像ディレクトリを指定
        image_dir = upload_dir
        
        # パイプライン実行（最初の図面IDを使用）
        if all_drawing_ids:
            pipeline_result = await pipeline.run_pipeline(
                project_id=project_id,
                drawing_id=all_drawing_ids[0],
                image_dir=image_dir
            )
            
            print(f"✅ [PIPELINE] 完了")
            print(f"   - ページ分析: {pipeline_result.pages_analyzed}ページ")
            print(f"   - 部材検出: {pipeline_result.members_detected}")
            print(f"   - DB登録: {pipeline_result.db_records_created}件")
            
            # AI判断のサマリーを取得
            decision_summary = await logger.get_decision_summary(project_id)
            
            return {
                "project_id": project_id,
                "status": pipeline_result.status,
                "num_drawings": len(files),
                "num_pages_analyzed": pipeline_result.pages_analyzed,
                "members_detected": pipeline_result.members_detected,
                "db_records_created": pipeline_result.db_records_created,
                "execution_time_ms": pipeline_result.execution_time_ms,
                "formwork_estimation": pipeline_result.formwork_estimation,
                "ai_decisions": decision_summary,
                "errors": pipeline_result.errors
            }
        else:
            return {
                "project_id": project_id,
                "status": "no_drawings",
                "message": "図面が処理されませんでした"
            }
    
    except Exception as e:
        print(f"❌ Error in batch upload: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))

