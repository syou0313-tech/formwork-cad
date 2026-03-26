"""
Local File Storage Service
Replaces Supabase Storage with local file system storage.
"""
import os
import uuid
import shutil
from pathlib import Path
from fastapi import UploadFile

class LocalStorageService:
    """Local file storage service"""
    
    def __init__(self, base_dir: str = None):
        """
        Initialize storage service.
        
        Args:
            base_dir: Base directory for file storage (default: /app/uploads)
        """
        self.base_dir = base_dir or os.getenv("UPLOAD_DIR", "/app/uploads")
        self._ensure_base_dir()
    
    def _ensure_base_dir(self):
        """Ensure base directory exists"""
        Path(self.base_dir).mkdir(parents=True, exist_ok=True)
    
    def _get_bucket_path(self, bucket_name: str) -> Path:
        """Get path for a bucket (subdirectory)"""
        bucket_path = Path(self.base_dir) / bucket_name
        bucket_path.mkdir(parents=True, exist_ok=True)
        return bucket_path
    
    def upload_file(
        self,
        bucket_name: str,
        file: UploadFile,
        project_id: str = None,
        custom_filename: str = None
    ) -> dict:
        """
        Upload a file to storage.
        
        Args:
            bucket_name: Bucket name (e.g., 'drawings')
            file: Uploaded file object
            project_id: Optional project ID for organizing files
            custom_filename: Optional custom filename
        
        Returns:
            Dict with storage_path and public_url
        """
        try:
            # Generate unique filename
            file_ext = Path(file.filename).suffix
            unique_id = str(uuid.uuid4())[:11]
            filename = custom_filename or f"{unique_id}{file_ext}"
            
            # Organize by project_id if provided
            if project_id:
                file_path = self._get_bucket_path(bucket_name) / project_id / filename
                file_path.parent.mkdir(parents=True, exist_ok=True)
                storage_path = f"{bucket_name}/{project_id}/{filename}"
            else:
                file_path = self._get_bucket_path(bucket_name) / filename
                storage_path = f"{bucket_name}/{filename}"
            
            # Save file
            with open(file_path, "wb") as buffer:
                shutil.copyfileobj(file.file, buffer)
            
            # Generate public URL (relative path for API access)
            public_url = f"/uploads/{storage_path}"
            
            return {
                "storage_path": storage_path,
                "public_url": public_url,
                "filename": filename
            }
        
        except Exception as e:
            print(f"❌ Upload error: {e}")
            raise
    
    def get_file_path(self, storage_path: str) -> Path:
        """
        Get absolute file path from storage path.
        
        Args:
            storage_path: Storage path (e.g., 'drawings/project_id/file.pdf')
        
        Returns:
            Absolute Path object
        """
        return Path(self.base_dir) / storage_path
    
    def file_exists(self, storage_path: str) -> bool:
        """Check if file exists"""
        return self.get_file_path(storage_path).exists()
    
    def delete_file(self, storage_path: str) -> bool:
        """
        Delete a file from storage.
        
        Args:
            storage_path: Storage path to delete
        
        Returns:
            True if deleted, False if not found
        """
        try:
            file_path = self.get_file_path(storage_path)
            if file_path.exists():
                file_path.unlink()
                return True
            return False
        except Exception as e:
            print(f"❌ Delete error: {e}")
            raise
    
    def get_public_url(self, storage_path: str) -> str:
        """Get public URL for a file"""
        return f"/uploads/{storage_path}"

# Global storage service instance
storage_service = LocalStorageService()

def get_storage_service() -> LocalStorageService:
    """Get storage service instance"""
    return storage_service
