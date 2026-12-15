"""
Invoices - the core of BTCPay-compatible payment flow.
Creates BEAM addresses, monitors payments, handles expiration/settlement.
"""
from fastapi import APIRouter, HTTPException, Depends, Query
from datetime import datetime, timedelta, timezone
from typing import Optional, List
from bson import ObjectId
from app.db import db
from app.models.schemas import (
    CreateInvoiceRequest, MarkInvoiceRequest, InvoiceStatus,
)
from app.services.auth import require_store_access, can_create_invoice, can_view_invoices
from app.services.beam_client import beam_api, BeamConnectionError
from app.config import (
    INVOICE_EXPIRATION_MINUTES, GROTH_PER_BEAM, DEFAULT_FEE_GROTH,
    HOST, PORT,
)

router = APIRouter(prefix="/api/v1", tags=["Invoices"])


def confirmations_for_policy(policy: str) -> int:
    return {
        "HighSpeed": 0,
        "MediumSpeed": 2,
        "LowMediumSpeed": 4,
        "LowSpeed": 6,
    }.get(policy, 2)


def invoice_response(inv):
    base_url = f"http://{HOST}:{PORT}"
    return {
        "id": inv["_id"],
        "storeId": inv["storeId"],
        "amount": inv["amount"],
        "currency": inv.get("currency", "BEAM"),
        "status": inv["status"],
        "orderId": inv.get("orderId"),
        "itemDesc": inv.get("itemDesc"),
        "checkoutLink": f"{base_url}/i/{inv['_id']}",
        "checkoutAddress": inv.get("checkoutAddress", ""),
        "amountDue": inv.get("amountDue", str(inv["amount"])),
        "amountPaid": inv.get("amountPaid", "0"),
        "rate": inv.get("rate"),
        "metadata": inv.get("metadata"),
        "checkout": inv.get("checkout"),
        "createdTime": inv["createdTime"],
        "expirationTime": inv["expirationTime"],
        "monitoringExpiration": inv.get("monitoringExpiration"),
        "payments": inv.get("payments", []),
    }


@router.get("/stores/{store_id}/invoices")
async def list_invoices(
    store_id: str,
    orderId: Optional[List[str]] = Query(None),
    status: Optional[List[str]] = Query(None),
    textSearch: Optional[str] = None,
    includeArchived: bool = False,
    skip: int = 0,
    take: int = 50,
    auth=Depends(can_view_invoices),
):
    query = {"storeId": store_id}
    if not includeArchived:
        query["archived"] = {"$ne": True}
    if orderId:
        query["orderId"] = {"$in": orderId}
    if status:
        query["status"] = {"$in": status}
    if textSearch:
        query["$or"] = [
            {"orderId": {"$regex": textSearch, "$options": "i"}},
            {"itemDesc": {"$regex": textSearch, "$options": "i"}},
            {"_id": {"$regex": textSearch, "$options": "i"}},
        ]

    invoices = await db.invoices.find(query).sort("createdTime", -1).skip(skip).limit(take).to_list(None)
    return [invoice_response(inv) for inv in invoices]


@router.post("/stores/{store_id}/invoices")
async def create_invoice(store_id: str, req: CreateInvoiceRequest, auth=Depends(can_create_invoice)):
    store = await db.stores.find_one({"_id": store_id})
    if not store:
        raise HTTPException(status_code=404, detail="Store not found")

    # Create a fresh BEAM address for this invoice
    try:
        address = beam_api.create_address(
            label=f"invoice:{store_id}",
            wallet_type="regular",
            expiration="never",
        )
    except BeamConnectionError:
        raise HTTPException(status_code=503, detail="BEAM wallet unavailable")

    now = datetime.now(timezone.utc)
    checkout = req.checkout or {}
    exp_minutes = (checkout.expirationMinutes if hasattr(checkout, "expirationMinutes") and checkout.expirationMinutes
                   else store.get("invoiceExpiration", INVOICE_EXPIRATION_MINUTES * 60) // 60)
    speed_policy = (checkout.speedPolicy.value if hasattr(checkout, "speedPolicy") and checkout.speedPolicy
                    else store.get("speedPolicy", "MediumSpeed"))

    # Convert amount to groth if currency is BEAM
    amount_groth = int(req.amount * GROTH_PER_BEAM) if req.currency == "BEAM" else int(req.amount)

    invoice_id = str(ObjectId())
    invoice_doc = {
        "_id": invoice_id,
        "storeId": store_id,
        "amount": req.amount,
        "amountGroth": amount_groth,
        "currency": req.currency,
        "status": InvoiceStatus.New.value,
        "orderId": req.orderId,
        "itemDesc": req.itemDesc,
        "checkoutAddress": address,
        "amountDue": str(req.amount),
        "amountPaid": "0",
        "amountPaidGroth": 0,
        "rate": None,
        "metadata": req.metadata or {},
        "checkout": {
            "speedPolicy": speed_policy,
            "expirationMinutes": exp_minutes,
            "paymentTolerance": checkout.paymentTolerance if hasattr(checkout, "paymentTolerance") else 0,
            "redirectUrl": checkout.redirectUrl if hasattr(checkout, "redirectUrl") else None,
            "redirectAutomatically": checkout.redirectAutomatically if hasattr(checkout, "redirectAutomatically") else False,
        },
        "notificationUrl": req.notificationUrl,
        "requiredConfirmations": confirmations_for_policy(speed_policy),
        "payments": [],
        "createdTime": now,
        "expirationTime": now + timedelta(minutes=exp_minutes),
        "monitoringExpiration": now + timedelta(minutes=exp_minutes + 60),
        "archived": False,
    }
    await db.invoices.insert_one(invoice_doc)

    # Store address mapping for payment monitoring
    await db.addresses.update_one(
        {"_id": address},
        {"$set": {
            "_id": address,
            "invoiceId": invoice_id,
            "storeId": store_id,
            "type": "regular",
            "balance": {"available": {}, "locked": {}},
            "comment": f"invoice:{invoice_id}",
            "create_time": now.timestamp(),
        }},
        upsert=True,
    )

    # Fire webhook
    await _fire_webhook(store_id, "InvoiceCreated", invoice_doc)

    return invoice_response(invoice_doc)


@router.get("/stores/{store_id}/invoices/{invoice_id}")
async def get_invoice(store_id: str, invoice_id: str, auth=Depends(can_view_invoices)):
    inv = await db.invoices.find_one({"_id": invoice_id, "storeId": store_id})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    return invoice_response(inv)


@router.put("/stores/{store_id}/invoices/{invoice_id}")
async def update_invoice(store_id: str, invoice_id: str, metadata: dict, auth=Depends(require_store_access)):
    inv = await db.invoices.find_one({"_id": invoice_id, "storeId": store_id})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    await db.invoices.update_one({"_id": invoice_id}, {"$set": {"metadata": metadata}})
    inv["metadata"] = metadata
    return invoice_response(inv)


@router.delete("/stores/{store_id}/invoices/{invoice_id}")
async def archive_invoice(store_id: str, invoice_id: str, auth=Depends(require_store_access)):
    result = await db.invoices.update_one(
        {"_id": invoice_id, "storeId": store_id},
        {"$set": {"archived": True}},
    )
    if result.modified_count == 0:
        raise HTTPException(status_code=404, detail="Invoice not found")
    return {"status": "ok"}


@router.post("/stores/{store_id}/invoices/{invoice_id}/unarchive")
async def unarchive_invoice(store_id: str, invoice_id: str, auth=Depends(require_store_access)):
    result = await db.invoices.update_one(
        {"_id": invoice_id, "storeId": store_id},
        {"$set": {"archived": False}},
    )
    if result.modified_count == 0:
        raise HTTPException(status_code=404, detail="Invoice not found")
    inv = await db.invoices.find_one({"_id": invoice_id})
    return invoice_response(inv)


@router.post("/stores/{store_id}/invoices/{invoice_id}/status")
async def mark_invoice_status(store_id: str, invoice_id: str, req: MarkInvoiceRequest, auth=Depends(require_store_access)):
    inv = await db.invoices.find_one({"_id": invoice_id, "storeId": store_id})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")

    current = inv["status"]
    target = req.status.value

    # BTCPay allows: New/Processing -> Invalid, Processing -> Settled
    allowed_transitions = {
        "New": ["Invalid"],
        "Processing": ["Invalid", "Settled"],
    }
    if target not in allowed_transitions.get(current, []):
        raise HTTPException(status_code=422, detail=f"Cannot transition from {current} to {target}")

    await db.invoices.update_one({"_id": invoice_id}, {"$set": {"status": target}})
    inv["status"] = target

    event_map = {"Invalid": "InvoiceInvalid", "Settled": "InvoiceSettled"}
    await _fire_webhook(store_id, event_map.get(target, ""), inv)

    return invoice_response(inv)


@router.get("/stores/{store_id}/invoices/{invoice_id}/payment-methods")
async def get_payment_methods(store_id: str, invoice_id: str, auth=Depends(can_view_invoices)):
    inv = await db.invoices.find_one({"_id": invoice_id, "storeId": store_id})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    return [{
        "paymentMethod": "BEAM",
        "cryptoCode": "BEAM",
        "destination": inv["checkoutAddress"],
        "amount": str(inv["amount"]),
        "amountPaid": inv.get("amountPaid", "0"),
        "totalPaid": inv.get("amountPaid", "0"),
        "networkFee": str(DEFAULT_FEE_GROTH / GROTH_PER_BEAM),
        "rate": inv.get("rate"),
        "payments": inv.get("payments", []),
    }]


async def _fire_webhook(store_id: str, event_type: str, invoice_doc: dict):
    """Queue webhook delivery for all store webhooks matching this event."""
    if not event_type:
        return
    webhooks = await db.webhooks.find({
        "storeId": store_id,
        "enabled": True,
        "$or": [{"events": []}, {"events": event_type}],
    }).to_list(None)

    for wh in webhooks:
        delivery = {
            "_id": str(ObjectId()),
            "webhookId": wh["_id"],
            "storeId": store_id,
            "event": event_type,
            "invoiceId": invoice_doc["_id"],
            "payload": {
                "type": event_type,
                "storeId": store_id,
                "invoiceId": invoice_doc["_id"],
                "orderId": invoice_doc.get("orderId"),
                "status": invoice_doc.get("status"),
                "amount": invoice_doc.get("amount"),
                "currency": invoice_doc.get("currency"),
                "metadata": invoice_doc.get("metadata"),
            },
            "url": wh["url"],
            "status": "pending",
            "timestamp": datetime.now(timezone.utc),
            "attempts": 0,
        }
        await db.webhook_deliveries.insert_one(delivery)
