from fastapi import APIRouter, HTTPException, Depends
from datetime import datetime, timezone
from bson import ObjectId
from app.db import db
from app.models.schemas import CreateApiKeyRequest, ApiKeyResponse
from app.services.auth import require_auth, create_api_key, get_api_key_or_token

router = APIRouter(prefix="/api/v1", tags=["API Keys"])


@router.post("/api-keys")
async def create_key(req: CreateApiKeyRequest, auth=Depends(require_auth)):
    key = create_api_key()
    key_doc = {
        "_id": str(ObjectId()),
        "key": key,
        "userId": auth["userId"],
        "label": req.label,
        "permissions": req.permissions,
        "created": datetime.now(timezone.utc),
    }
    await db.api_keys.insert_one(key_doc)
    return {
        "apiKey": key,
        "label": req.label,
        "permissions": req.permissions,
        "created": key_doc["created"],
    }


@router.get("/api-keys/current")
async def get_current_key(auth=Depends(get_api_key_or_token)):
    if auth["type"] != "apikey":
        return {"permissions": auth["permissions"], "type": "jwt"}
    key_doc = await db.api_keys.find_one({"_id": auth["keyId"], "userId": auth["userId"]})
    if not key_doc:
        raise HTTPException(status_code=404, detail="No API key found")
    return {
        "apiKey": key_doc["key"][:8] + "...",
        "label": key_doc.get("label"),
        "permissions": key_doc.get("permissions", []),
        "created": key_doc["created"],
    }


@router.delete("/api-keys/{key_id}")
async def revoke_key(key_id: str, auth=Depends(require_auth)):
    result = await db.api_keys.delete_one({"_id": key_id, "userId": auth["userId"]})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="API key not found")
    return {"status": "ok"}
