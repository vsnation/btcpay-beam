"""
Monitors payment requests: updates status when associated invoices are settled,
and marks expired payment requests.
"""
import asyncio
import logging
from datetime import datetime, timezone
from app.db import db

logger = logging.getLogger(__name__)


async def check_payment_requests():
    pending = await db.payment_requests.find({"status": "Pending"}).to_list(None)

    for pr in pending:
        # Check expiry
        if pr.get("expiryDate") and pr["expiryDate"] < datetime.now(timezone.utc):
            await db.payment_requests.update_one(
                {"_id": pr["_id"]},
                {"$set": {"status": "Expired"}},
            )
            continue

        # Check if enough collected via settled invoices
        invoice_ids = pr.get("invoiceIds", [])
        if not invoice_ids:
            continue

        settled_invoices = await db.invoices.find({
            "_id": {"$in": invoice_ids},
            "status": "Settled",
        }).to_list(None)

        total_collected = sum(
            float(inv.get("amountPaid", "0")) for inv in settled_invoices
        )

        if total_collected != pr.get("amountCollected", 0):
            await db.payment_requests.update_one(
                {"_id": pr["_id"]},
                {"$set": {"amountCollected": total_collected}},
            )

        if total_collected >= pr["amount"]:
            await db.payment_requests.update_one(
                {"_id": pr["_id"]},
                {"$set": {"status": "Completed", "amountCollected": total_collected}},
            )
            logger.info(f"Payment request {pr['_id']} completed")


async def run_payment_request_monitor():
    logger.info("Payment request monitor started")
    while True:
        try:
            await check_payment_requests()
        except Exception as e:
            logger.error(f"Payment request monitor error: {e}", exc_info=True)
        await asyncio.sleep(30)
