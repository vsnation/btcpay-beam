from fastapi import APIRouter, HTTPException, Depends
from datetime import datetime, timezone
from bson import ObjectId
from app.db import db
from app.models.schemas import CreateWebhookRequest, UpdateWebhookRequest
from app.services.auth import require_store_access

router = APIRouter(prefix="/api/v1", tags=["Webhooks"])


def webhook_response(wh):
    return {
        "id": wh["_id"],
        "storeId": wh["storeId"],
        "url": wh["url"],
        "events": wh.get("events", []),
        "enabled": wh.get("enabled", True),
        "automaticRedelivery": wh.get("automaticRedelivery", True),
        "created": wh["created"],
    }


@router.get("/stores/{store_id}/webhooks")
async def list_webhooks(store_id: str, auth=Depends(require_store_access)):
    webhooks = await db.webhooks.find({"storeId": store_id}).to_list(None)
    return [webhook_response(wh) for wh in webhooks]


@router.post("/stores/{store_id}/webhooks")
async def create_webhook(store_id: str, req: CreateWebhookRequest, auth=Depends(require_store_access)):
    wh_id = str(ObjectId())
    wh_doc = {
        "_id": wh_id,
        "storeId": store_id,
        "url": req.url,
        "events": req.events,
        "secret": req.secret,
        "enabled": req.enabled,
        "automaticRedelivery": req.automaticRedelivery,
        "created": datetime.now(timezone.utc),
    }
    await db.webhooks.insert_one(wh_doc)
    return webhook_response(wh_doc)


@router.get("/stores/{store_id}/webhooks/{webhook_id}")
async def get_webhook(store_id: str, webhook_id: str, auth=Depends(require_store_access)):
    wh = await db.webhooks.find_one({"_id": webhook_id, "storeId": store_id})
    if not wh:
        raise HTTPException(status_code=404, detail="Webhook not found")
    return webhook_response(wh)


@router.put("/stores/{store_id}/webhooks/{webhook_id}")
async def update_webhook(store_id: str, webhook_id: str, req: UpdateWebhookRequest, auth=Depends(require_store_access)):
    wh = await db.webhooks.find_one({"_id": webhook_id, "storeId": store_id})
    if not wh:
        raise HTTPException(status_code=404, detail="Webhook not found")
    updates = {}
    if req.url is not None:
        updates["url"] = req.url
    if req.events is not None:
        updates["events"] = req.events
    if req.secret is not None:
        updates["secret"] = req.secret
    if req.enabled is not None:
        updates["enabled"] = req.enabled
    if req.automaticRedelivery is not None:
        updates["automaticRedelivery"] = req.automaticRedelivery
    if updates:
        await db.webhooks.update_one({"_id": webhook_id}, {"$set": updates})
        wh.update(updates)
    return webhook_response(wh)


@router.delete("/stores/{store_id}/webhooks/{webhook_id}")
async def delete_webhook(store_id: str, webhook_id: str, auth=Depends(require_store_access)):
    result = await db.webhooks.delete_one({"_id": webhook_id, "storeId": store_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Webhook not found")
    return {"status": "ok"}


async def _webhook_or_404(store_id: str, webhook_id: str):
    wh = await db.webhooks.find_one({"_id": webhook_id, "storeId": store_id})
    if not wh:
        raise HTTPException(status_code=404, detail="Webhook not found")
    return wh


@router.get("/stores/{store_id}/webhooks/{webhook_id}/deliveries")
async def list_deliveries(store_id: str, webhook_id: str, auth=Depends(require_store_access)):
    await _webhook_or_404(store_id, webhook_id)
    deliveries = await db.webhook_deliveries.find(
        {"webhookId": webhook_id}
    ).sort("timestamp", -1).limit(25).to_list(None)
    return deliveries


@router.post("/stores/{store_id}/webhooks/{webhook_id}/deliveries/{delivery_id}/redeliver")
async def redeliver(store_id: str, webhook_id: str, delivery_id: str, auth=Depends(require_store_access)):
    await _webhook_or_404(store_id, webhook_id)
    delivery = await db.webhook_deliveries.find_one({"_id": delivery_id, "webhookId": webhook_id})
    if not delivery:
        raise HTTPException(status_code=404, detail="Delivery not found")
    await db.webhook_deliveries.update_one(
        {"_id": delivery_id},
        {"$set": {"status": "pending", "attempts": 0}},
    )
    return {"status": "queued"}
