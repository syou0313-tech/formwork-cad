from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime

router = APIRouter()

class FeedbackEvent(BaseModel):
    annotation_id: str
    action: str  # 'update', 'delete', 'add'
    new_points: Optional[List[float]] = None
    timestamp: str

class AnnotationSave(BaseModel):
    annotations: List[dict]

# In-memory storage for demo (replace with database in production)
feedback_events = []
saved_annotations = []

@router.post("/")
async def record_feedback(event: FeedbackEvent):
    """Record user feedback for Human-in-the-Loop learning"""
    feedback_events.append({
        **event.dict(),
        "received_at": datetime.utcnow().isoformat()
    })
    
    print(f"📝 Feedback recorded: {event.action} on {event.annotation_id}")
    
    return {
        "status": "recorded",
        "feedback_id": len(feedback_events),
        "message": "Feedback will be used to improve AI accuracy"
    }

@router.get("/analytics")
async def get_feedback_analytics():
    """Get feedback analytics for monitoring"""
    total_events = len(feedback_events)
    action_counts = {}
    
    for event in feedback_events:
        action = event.get("action", "unknown")
        action_counts[action] = action_counts.get(action, 0) + 1
    
    return {
        "total_feedback_events": total_events,
        "action_distribution": action_counts,
        "latest_events": feedback_events[-10:] if feedback_events else []
    }

@router.post("/annotations/save")
async def save_annotations(data: AnnotationSave):
    """Save edited annotations"""
    saved_annotations.clear()
    saved_annotations.extend(data.annotations)
    
    print(f"💾 Saved {len(data.annotations)} annotations")
    
    return {
        "status": "saved",
        "count": len(data.annotations),
        "message": "Annotations saved successfully"
    }

@router.get("/annotations")
async def get_saved_annotations():
    """Retrieve saved annotations"""
    return {
        "annotations": saved_annotations,
        "count": len(saved_annotations)
    }
