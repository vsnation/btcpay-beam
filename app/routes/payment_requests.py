from fastapi import APIRouter, HTTPException, Depends
from datetime import datetime, timezone
from bson import ObjectId
from app.db import db
from app.models.schemas import CreatePaymentRequestRequest
from app.services.auth import require_store_access

router = APIRouter(prefix="/api/v1", tags=["Payment Requests"])


def pr_response(pr):
    return {
        "id": pr["_id"],
        "storeId": pr["storeId"],
        "title": pr["title"],
        "amount": pr["amount"],
        "currency": pr.get("currency", "BEAM"),
        "status": pr["status"],
        "description": pr.get("description"),
        "expiryDate": pr.get("expiryDate"),
        "email": pr.get("email"),
        "allowCustomPaymentAmounts": pr.get("allowCustomPaymentAmounts", False),
        "createdTime": pr["createdTime"],
        "amountCollected": pr.get("amountCollected", 0),
        "invoiceIds": pr.get("invoiceIds", []),
    }


@router.get("/stores/{store_id}/payment-requests")
async def list_payment_requests(store_id: str, auth=Depends(require_store_access)):
    prs = await db.payment_requests.find({"storeId": store_id}).sort("createdTime", -1).to_list(None)
    return [pr_response(pr) for pr in prs]


@router.post("/stores/{store_id}/payment-requests")
async def create_payment_request(store_id: str, req: CreatePaymentRequestRequest, auth=Depends(require_store_access)):
    store = await db.stores.find_one({"_id": store_id})
    if not store:
        raise HTTPException(status_code=404, detail="Store not found")

    pr_id = str(ObjectId())
    pr_doc = {
        "_id": pr_id,
        "storeId": store_id,
        "title": req.title,
        "amount": req.amount,
        "currency": req.currency,
        "status": "Pending",
        "description": req.description,
        "expiryDate": req.expiryDate,
        "email": req.email,
        "allowCustomPaymentAmounts": req.allowCustomPaymentAmounts,
        "amountCollected": 0,
        "invoiceIds": [],
        "createdTime": datetime.now(timezone.utc),
    }
    await db.payment_requests.insert_one(pr_doc)
    return pr_response(pr_doc)


@router.get("/stores/{store_id}/payment-requests/{pr_id}")
async def get_payment_request(store_id: str, pr_id: str, auth=Depends(require_store_access)):
    pr = await db.payment_requests.find_one({"_id": pr_id, "storeId": store_id})
    if not pr:
        raise HTTPException(status_code=404, detail="Payment request not found")
    return pr_response(pr)


@router.put("/stores/{store_id}/payment-requests/{pr_id}")
async def update_payment_request(store_id: str, pr_id: str, req: CreatePaymentRequestRequest, auth=Depends(require_store_access)):
    pr = await db.payment_requests.find_one({"_id": pr_id, "storeId": store_id})
    if not pr:
        raise HTTPException(status_code=404, detail="Payment request not found")
    updates = {
        "title": req.title,
        "amount": req.amount,
        "currency": req.currency,
        "description": req.description,
        "expiryDate": req.expiryDate,
        "email": req.email,
        "allowCustomPaymentAmounts": req.allowCustomPaymentAmounts,
    }
    await db.payment_requests.update_one({"_id": pr_id}, {"$set": updates})
    pr.update(updates)
    return pr_response(pr)


@router.delete("/stores/{store_id}/payment-requests/{pr_id}")
async def delete_payment_request(store_id: str, pr_id: str, auth=Depends(require_store_access)):
    result = await db.payment_requests.delete_one({"_id": pr_id, "storeId": store_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Payment request not found")
    return {"status": "ok"}


@router.post("/stores/{store_id}/payment-requests/{pr_id}/pay")
async def pay_payment_request(store_id: str, pr_id: str, amount: float = None, auth=Depends(require_store_access)):
    """Create an invoice to pay this payment request (BTCPay-compatible flow)."""
    from app.routes.invoices import create_invoice
    from app.models.schemas import CreateInvoiceRequest

    pr = await db.payment_requests.find_one({"_id": pr_id, "storeId": store_id})
    if not pr:
        raise HTTPException(status_code=404, detail="Payment request not found")
    if pr["status"] == "Completed":
        raise HTTPException(status_code=422, detail="Payment request already completed")

    pay_amount = amount or (pr["amount"] - pr.get("amountCollected", 0))
    invoice_req = CreateInvoiceRequest(
        amount=pay_amount,
        currency=pr.get("currency", "BEAM"),
        orderId=f"pr_{pr_id}",
        itemDesc=pr["title"],
        metadata={"paymentRequestId": pr_id},
    )
    invoice = await create_invoice(store_id, invoice_req, auth)

    await db.payment_requests.update_one(
        {"_id": pr_id},
        {"$push": {"invoiceIds": invoice["id"]}},
    )
    return invoice
