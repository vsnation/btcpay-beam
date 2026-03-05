from fastapi import APIRouter, HTTPException, Depends
from datetime import datetime, timezone
from bson import ObjectId
from app.db import db
from app.services.auth import require_auth

router = APIRouter(prefix="/api/v1", tags=["Notifications"])


@router.get("/users/me/notifications")
async def list_notifications(seen: bool = None, skip: int = 0, take: int = 50, auth=Depends(require_auth)):
    query = {"userId": auth["userId"]}
    if seen is not None:
        query["seen"] = seen
    notifs = await db.notifications.find(query).sort("createdTime", -1).skip(skip).limit(take).to_list(None)
    return notifs


@router.put("/users/me/notifications/{notif_id}")
async def mark_notification(notif_id: str, seen: bool = True, auth=Depends(require_auth)):
    result = await db.notifications.update_one(
        {"_id": notif_id, "userId": auth["userId"]},
        {"$set": {"seen": seen}},
    )
    if result.modified_count == 0:
        raise HTTPException(status_code=404, detail="Notification not found")
    return {"status": "ok"}


@router.delete("/users/me/notifications/{notif_id}")
async def delete_notification(notif_id: str, auth=Depends(require_auth)):
    result = await db.notifications.delete_one({"_id": notif_id, "userId": auth["userId"]})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Notification not found")
    return {"status": "ok"}
