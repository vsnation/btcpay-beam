"""
Invoice Payment Monitor - watches BEAM blockchain for incoming payments.
Same pattern as BeamPay/process_payments.py: polls wallet tx_list,
matches transactions to invoice addresses, updates invoice status.
"""
import asyncio
import logging
from datetime import datetime, timezone
from app.db import db
from app.services.beam_client import beam_api, BeamConnectionError
from app.config import GROTH_PER_BEAM

logger = logging.getLogger(__name__)


async def check_invoice_payments():
    """Scan wallet transactions for payments to invoice addresses."""
    try:
        txs = beam_api.tx_list(count=200, skip=0)
    except BeamConnectionError:
        logger.warning("Cannot reach BEAM wallet - skipping payment check")
        return

    if not isinstance(txs, list):
        return

    for tx in txs:
        tx_id = tx.get("txId", "")
        receiver = tx.get("receiver", "")
        status = tx.get("status")
        value = tx.get("value", 0)
        asset_id = tx.get("asset_id", 0)
        confirmations = tx.get("confirmations", 0)
        income = tx.get("income", False)

        if not income or not receiver:
            continue

        # Only process BEAM payments (asset_id 0)
        if asset_id != 0:
            continue

        # Find invoice linked to this address
        invoice = await db.invoices.find_one({
            "checkoutAddress": receiver,
            "status": {"$in": ["New", "Processing"]},
        })
        if not invoice:
            continue

        # Check if we already recorded this payment
        existing = await db.payments.find_one({"txId": tx_id})
        if existing:
            # Update confirmation count
            if existing.get("confirmations", 0) != confirmations or existing.get("status") != status:
                await db.payments.update_one(
                    {"txId": tx_id},
                    {"$set": {"confirmations": confirmations, "status": status}},
                )
            # Check if newly confirmed
            if status == 3 and existing.get("status") != 3:
                await _handle_confirmed_payment(invoice, tx)
            continue

        # New payment detected
        payment_doc = {
            "txId": tx_id,
            "invoiceId": invoice["_id"],
            "storeId": invoice["storeId"],
            "address": receiver,
            "value": value,
            "valueBeam": value / GROTH_PER_BEAM,
            "asset_id": asset_id,
            "status": status,
            "confirmations": confirmations,
            "kernel": tx.get("kernel", ""),
            "create_time": tx.get("create_time"),
            "detectedAt": datetime.now(timezone.utc),
        }
        await db.payments.insert_one(payment_doc)

        # Update invoice with payment
        amount_paid_groth = invoice.get("amountPaidGroth", 0) + value
        amount_paid_beam = amount_paid_groth / GROTH_PER_BEAM

        payment_entry = {
            "txId": tx_id,
            "value": value / GROTH_PER_BEAM,
            "status": _tx_status_string(status),
            "confirmations": confirmations,
            "receivedTime": datetime.now(timezone.utc).isoformat(),
        }

        updates = {
            "amountPaidGroth": amount_paid_groth,
            "amountPaid": str(amount_paid_beam),
            "amountDue": str(max(0, invoice["amount"] - amount_paid_beam)),
        }

        # Determine new invoice status
        required_confs = invoice.get("requiredConfirmations", 2)
        tolerance = invoice.get("checkout", {}).get("paymentTolerance", 0) / 100
        target_groth = invoice["amountGroth"]
        threshold_groth = int(target_groth * (1 - tolerance))

        if amount_paid_groth >= threshold_groth:
            if status == 3 and confirmations >= required_confs:
                updates["status"] = "Settled"
            elif status in (0, 1, 5):  # pending/registering
                updates["status"] = "Processing"
            elif status == 3:  # confirmed but not enough confs
                updates["status"] = "Processing"

        await db.invoices.update_one(
            {"_id": invoice["_id"]},
            {"$set": updates, "$push": {"payments": payment_entry}},
        )

        # Queue webhook
        event = None
        if updates.get("status") == "Processing" and invoice["status"] == "New":
            event = "InvoiceReceivedPayment"
        elif updates.get("status") == "Settled":
            event = "InvoiceSettled"

        if event:
            await _queue_webhook(invoice["storeId"], event, invoice["_id"])

        logger.info(f"Payment detected: {value/GROTH_PER_BEAM} BEAM for invoice {invoice['_id']}")


async def _handle_confirmed_payment(invoice, tx):
    """Handle a payment that just got confirmed."""
    all_payments = await db.payments.find({"invoiceId": invoice["_id"]}).to_list(None)
    total_confirmed_groth = sum(
        p["value"] for p in all_payments
        if p.get("status") == 3
    )

    required_confs = invoice.get("requiredConfirmations", 2)
    tolerance = invoice.get("checkout", {}).get("paymentTolerance", 0) / 100
    target_groth = invoice["amountGroth"]
    threshold_groth = int(target_groth * (1 - tolerance))

    if total_confirmed_groth >= threshold_groth:
        min_confs = min(p.get("confirmations", 0) for p in all_payments if p.get("status") == 3)
        if min_confs >= required_confs and invoice["status"] != "Settled":
            await db.invoices.update_one(
                {"_id": invoice["_id"]},
                {"$set": {"status": "Settled"}},
            )
            await _queue_webhook(invoice["storeId"], "InvoiceSettled", invoice["_id"])
            logger.info(f"Invoice {invoice['_id']} settled!")


async def check_expired_invoices():
    """Mark expired invoices."""
    now = datetime.now(timezone.utc)
    expired = await db.invoices.find({
        "status": "New",
        "expirationTime": {"$lt": now},
    }).to_list(None)

    for inv in expired:
        await db.invoices.update_one(
            {"_id": inv["_id"]},
            {"$set": {"status": "Expired"}},
        )
        await _queue_webhook(inv["storeId"], "InvoiceExpired", inv["_id"])
        logger.info(f"Invoice {inv['_id']} expired")


async def check_processing_invoices():
    """Re-check processing invoices for sufficient confirmations."""
    processing = await db.invoices.find({"status": "Processing"}).to_list(None)

    for inv in processing:
        payments = await db.payments.find({"invoiceId": inv["_id"]}).to_list(None)
        if not payments:
            continue

        # Refresh transaction statuses from wallet
        for p in payments:
            try:
                tx_info = beam_api.tx_status(p["txId"])
                new_status = tx_info.get("status")
                new_confs = tx_info.get("confirmations", 0)
                if new_status != p.get("status") or new_confs != p.get("confirmations"):
                    await db.payments.update_one(
                        {"txId": p["txId"]},
                        {"$set": {"status": new_status, "confirmations": new_confs}},
                    )
                    p["status"] = new_status
                    p["confirmations"] = new_confs
            except Exception:
                pass

        # Check if all confirmed
        total_confirmed_groth = sum(p["value"] for p in payments if p.get("status") == 3)
        required_confs = inv.get("requiredConfirmations", 2)
        tolerance = inv.get("checkout", {}).get("paymentTolerance", 0) / 100
        threshold_groth = int(inv["amountGroth"] * (1 - tolerance))

        if total_confirmed_groth >= threshold_groth:
            min_confs = min(
                (p.get("confirmations", 0) for p in payments if p.get("status") == 3),
                default=0,
            )
            if min_confs >= required_confs:
                await db.invoices.update_one(
                    {"_id": inv["_id"]},
                    {"$set": {"status": "Settled"}},
                )
                await _queue_webhook(inv["storeId"], "InvoiceSettled", inv["_id"])
                logger.info(f"Invoice {inv['_id']} settled after confirmation")


async def _queue_webhook(store_id: str, event: str, invoice_id: str):
    from bson import ObjectId
    inv = await db.invoices.find_one({"_id": invoice_id})
    webhooks = await db.webhooks.find({
        "storeId": store_id,
        "enabled": True,
        "$or": [{"events": []}, {"events": event}],
    }).to_list(None)

    for wh in webhooks:
        await db.webhook_deliveries.insert_one({
            "_id": str(ObjectId()),
            "webhookId": wh["_id"],
            "storeId": store_id,
            "event": event,
            "invoiceId": invoice_id,
            "payload": {
                "type": event,
                "storeId": store_id,
                "invoiceId": invoice_id,
                "orderId": inv.get("orderId") if inv else None,
                "status": inv.get("status") if inv else None,
                "amount": inv.get("amount") if inv else None,
                "currency": inv.get("currency") if inv else None,
            },
            "url": wh["url"],
            "status": "pending",
            "timestamp": datetime.now(timezone.utc),
            "attempts": 0,
        })


def _tx_status_string(status: int) -> str:
    return {
        0: "Pending",
        1: "InProgress",
        2: "Cancelled",
        3: "Completed",
        4: "Failed",
        5: "Registering",
    }.get(status, f"Unknown({status})")


async def run_invoice_monitor():
    """Main loop - runs continuously, same as BeamPay process_payments.py."""
    logger.info("Invoice monitor started")
    while True:
        try:
            await check_invoice_payments()
            await check_expired_invoices()
            await check_processing_invoices()
        except Exception as e:
            logger.error(f"Invoice monitor error: {e}", exc_info=True)
        await asyncio.sleep(10)
