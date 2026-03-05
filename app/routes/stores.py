from fastapi import APIRouter, HTTPException, Depends
from datetime import datetime, timezone
from bson import ObjectId
from app.db import db
from app.models.schemas import CreateStoreRequest, UpdateStoreRequest
from app.services.auth import require_auth
from app.config import INVOICE_EXPIRATION_MINUTES

router = APIRouter(prefix="/api/v1", tags=["Stores"])


def store_response(s):
    return {
        "id": s["_id"],
        "name": s["name"],
        "defaultPaymentMethod": s.get("defaultPaymentMethod", "BEAM"),
        "speedPolicy": s.get("speedPolicy", "MediumSpeed"),
        "invoiceExpiration": s.get("invoiceExpiration", INVOICE_EXPIRATION_MINUTES * 60),
        "networkFeeMode": s.get("networkFeeMode", "Always"),
        "customLogo": s.get("customLogo"),
        "customCSS": s.get("customCSS"),
        "created": s["created"],
    }


async def get_store_or_404(store_id: str, user_id: str):
    store = await db.stores.find_one({"_id": store_id})
    if not store:
        raise HTTPException(status_code=404, detail="Store not found")
    if store["ownerId"] != user_id:
        # Check if user has access via store_users
        access = await db.store_users.find_one({"storeId": store_id, "userId": user_id})
        if not access:
            raise HTTPException(status_code=403, detail="No access to this store")
    return store


@router.get("/stores")
async def list_stores(auth=Depends(require_auth)):
    stores = await db.stores.find({"ownerId": auth["userId"]}).to_list(None)
    return [store_response(s) for s in stores]


@router.post("/stores")
async def create_store(req: CreateStoreRequest, auth=Depends(require_auth)):
    store_id = str(ObjectId())
    store_doc = {
        "_id": store_id,
        "name": req.name,
        "ownerId": auth["userId"],
        "defaultPaymentMethod": req.defaultPaymentMethod,
        "speedPolicy": req.speedPolicy.value,
        "invoiceExpiration": INVOICE_EXPIRATION_MINUTES * 60,
        "networkFeeMode": req.networkFeeMode,
        "customLogo": None,
        "customCSS": None,
        "created": datetime.now(timezone.utc),
    }
    await db.stores.insert_one(store_doc)
    return store_response(store_doc)


@router.get("/stores/{store_id}")
async def get_store(store_id: str, auth=Depends(require_auth)):
    store = await get_store_or_404(store_id, auth["userId"])
    return store_response(store)


@router.put("/stores/{store_id}")
async def update_store(store_id: str, req: UpdateStoreRequest, auth=Depends(require_auth)):
    store = await get_store_or_404(store_id, auth["userId"])
    updates = {}
    if req.name is not None:
        updates["name"] = req.name
    if req.speedPolicy is not None:
        updates["speedPolicy"] = req.speedPolicy.value
    if req.invoiceExpiration is not None:
        updates["invoiceExpiration"] = req.invoiceExpiration
    if req.networkFeeMode is not None:
        updates["networkFeeMode"] = req.networkFeeMode
    if req.customLogo is not None:
        updates["customLogo"] = req.customLogo
    if req.customCSS is not None:
        updates["customCSS"] = req.customCSS

    if updates:
        await db.stores.update_one({"_id": store_id}, {"$set": updates})
        store.update(updates)
    return store_response(store)


@router.delete("/stores/{store_id}")
async def delete_store(store_id: str, auth=Depends(require_auth)):
    store = await get_store_or_404(store_id, auth["userId"])
    if store["ownerId"] != auth["userId"]:
        raise HTTPException(status_code=403, detail="Only owner can delete store")
    await db.stores.delete_one({"_id": store_id})
    return {"status": "ok"}
