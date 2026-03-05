"""
Pull Payments & Payouts - BTCPay compatible.
Pull payments allow external parties to claim payouts from a store.
"""
from fastapi import APIRouter, HTTPException, Depends
from datetime import datetime, timezone
from bson import ObjectId
from app.db import db
from app.models.schemas import CreatePullPaymentRequest, CreatePayoutRequest
from app.services.auth import require_auth
from app.config import GROTH_PER_BEAM, DEFAULT_FEE_GROTH

router = APIRouter(prefix="/api/v1", tags=["Pull Payments"])


def pp_response(pp):
    return {
        "id": pp["_id"],
        "storeId": pp["storeId"],
        "name": pp["name"],
        "amount": pp["amount"],
        "currency": pp.get("currency", "BEAM"),
        "amountClaimed": pp.get("amountClaimed", 0),
        "period": pp.get("period"),
        "startsAt": pp.get("startsAt"),
        "expiresAt": pp.get("expiresAt"),
        "archived": pp.get("archived", False),
        "autoApproveClaims": pp.get("autoApproveClaims", False),
        "created": pp["created"],
    }


def payout_response(po):
    return {
        "id": po["_id"],
        "pullPaymentId": po["pullPaymentId"],
        "destination": po["destination"],
        "amount": po["amount"],
        "status": po["status"],
        "createdTime": po["createdTime"],
        "paymentTxId": po.get("paymentTxId"),
    }


@router.get("/stores/{store_id}/pull-payments")
async def list_pull_payments(store_id: str, includeArchived: bool = False, auth=Depends(require_auth)):
    query = {"storeId": store_id}
    if not includeArchived:
        query["archived"] = {"$ne": True}
    pps = await db.pull_payments.find(query).sort("created", -1).to_list(None)
    return [pp_response(pp) for pp in pps]


@router.post("/stores/{store_id}/pull-payments")
async def create_pull_payment(store_id: str, req: CreatePullPaymentRequest, auth=Depends(require_auth)):
    store = await db.stores.find_one({"_id": store_id})
    if not store:
        raise HTTPException(status_code=404, detail="Store not found")

    pp_id = str(ObjectId())
    pp_doc = {
        "_id": pp_id,
        "storeId": store_id,
        "name": req.name,
        "amount": req.amount,
        "currency": req.currency,
        "amountClaimed": 0,
        "period": req.period,
        "startsAt": req.startsAt,
        "expiresAt": req.expiresAt,
        "autoApproveClaims": req.autoApproveClaims,
        "archived": False,
        "created": datetime.now(timezone.utc),
    }
    await db.pull_payments.insert_one(pp_doc)
    return pp_response(pp_doc)


@router.get("/pull-payments/{pp_id}")
async def get_pull_payment(pp_id: str):
    """Public endpoint - no auth required (same as BTCPay)."""
    pp = await db.pull_payments.find_one({"_id": pp_id})
    if not pp:
        raise HTTPException(status_code=404, detail="Pull payment not found")
    return pp_response(pp)


@router.delete("/stores/{store_id}/pull-payments/{pp_id}")
async def archive_pull_payment(store_id: str, pp_id: str, auth=Depends(require_auth)):
    result = await db.pull_payments.update_one(
        {"_id": pp_id, "storeId": store_id},
        {"$set": {"archived": True}},
    )
    if result.modified_count == 0:
        raise HTTPException(status_code=404, detail="Pull payment not found")
    return {"status": "ok"}


@router.get("/pull-payments/{pp_id}/payouts")
async def list_payouts(pp_id: str):
    payouts = await db.payouts.find({"pullPaymentId": pp_id}).sort("createdTime", -1).to_list(None)
    return [payout_response(po) for po in payouts]


@router.post("/pull-payments/{pp_id}/payouts")
async def create_payout(pp_id: str, req: CreatePayoutRequest):
    """Public endpoint - anyone with the pull payment link can claim."""
    pp = await db.pull_payments.find_one({"_id": pp_id})
    if not pp:
        raise HTTPException(status_code=404, detail="Pull payment not found")
    if pp.get("archived"):
        raise HTTPException(status_code=422, detail="Pull payment is archived")

    now = datetime.now(timezone.utc)
    if pp.get("expiresAt") and pp["expiresAt"] < now:
        raise HTTPException(status_code=422, detail="Pull payment has expired")
    if pp.get("startsAt") and pp["startsAt"] > now:
        raise HTTPException(status_code=422, detail="Pull payment has not started yet")

    remaining = pp["amount"] - pp.get("amountClaimed", 0)
    if req.amount > remaining:
        raise HTTPException(status_code=422, detail=f"Amount exceeds remaining: {remaining}")

    payout_id = str(ObjectId())
    initial_status = "AwaitingPayment" if pp.get("autoApproveClaims") else "AwaitingApproval"
    payout_doc = {
        "_id": payout_id,
        "pullPaymentId": pp_id,
        "storeId": pp["storeId"],
        "destination": req.destination,
        "amount": req.amount,
        "amountGroth": int(req.amount * GROTH_PER_BEAM),
        "status": initial_status,
        "createdTime": now,
        "paymentTxId": None,
    }
    await db.payouts.insert_one(payout_doc)
    await db.pull_payments.update_one(
        {"_id": pp_id},
        {"$inc": {"amountClaimed": req.amount}},
    )
    return payout_response(payout_doc)


@router.post("/stores/{store_id}/payouts/{payout_id}/approve")
async def approve_payout(store_id: str, payout_id: str, auth=Depends(require_auth)):
    payout = await db.payouts.find_one({"_id": payout_id, "storeId": store_id})
    if not payout:
        raise HTTPException(status_code=404, detail="Payout not found")
    if payout["status"] != "AwaitingApproval":
        raise HTTPException(status_code=422, detail=f"Cannot approve payout in status: {payout['status']}")

    await db.payouts.update_one(
        {"_id": payout_id},
        {"$set": {"status": "AwaitingPayment"}},
    )
    payout["status"] = "AwaitingPayment"
    return payout_response(payout)


@router.post("/stores/{store_id}/payouts/{payout_id}/cancel")
async def cancel_payout(store_id: str, payout_id: str, auth=Depends(require_auth)):
    payout = await db.payouts.find_one({"_id": payout_id, "storeId": store_id})
    if not payout:
        raise HTTPException(status_code=404, detail="Payout not found")
    if payout["status"] in ["Completed", "Cancelled"]:
        raise HTTPException(status_code=422, detail=f"Cannot cancel payout in status: {payout['status']}")

    await db.payouts.update_one({"_id": payout_id}, {"$set": {"status": "Cancelled"}})

    # Return amount to pull payment
    await db.pull_payments.update_one(
        {"_id": payout["pullPaymentId"]},
        {"$inc": {"amountClaimed": -payout["amount"]}},
    )
    payout["status"] = "Cancelled"
    return payout_response(payout)
