"""
Webhook delivery worker - same pattern as BeamPay/webhook_worker.py.
Sends webhook payloads to registered URLs with retries and exponential backoff.
"""
import asyncio
import hashlib
import hmac
import json
import logging
from datetime import datetime, timezone
import aiohttp
from app.db import db

logger = logging.getLogger(__name__)

MAX_RETRIES = 5
INITIAL_RETRY_DELAY = 5
WEBHOOK_TIMEOUT = 10


def compute_signature(secret: str, payload: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()


async def send_webhook(session: aiohttp.ClientSession, delivery: dict) -> bool:
    url = delivery["url"]
    payload = delivery.get("payload", {})
    payload_bytes = json.dumps(payload).encode()

    # Get webhook secret
    webhook = await db.webhooks.find_one({"_id": delivery["webhookId"]})
    headers = {"Content-Type": "application/json"}
    if webhook and webhook.get("secret"):
        headers["BTCPay-Sig"] = compute_signature(webhook["secret"], payload_bytes)

    try:
        async with session.post(
            url,
            data=payload_bytes,
            headers=headers,
            timeout=aiohttp.ClientTimeout(total=WEBHOOK_TIMEOUT),
        ) as response:
            status = response.status
            body = await response.text()
            if 200 <= status < 300:
                logger.info(f"Webhook delivered to {url} (status {status})")
                return True
            else:
                logger.warning(f"Webhook {url} returned {status}: {body[:200]}")
                return False
    except (aiohttp.ClientError, asyncio.TimeoutError) as e:
        logger.warning(f"Webhook delivery failed for {url}: {e}")
        return False


async def process_pending_deliveries():
    """Find pending webhook deliveries and send them."""
    pending = await db.webhook_deliveries.find({
        "status": "pending",
        "attempts": {"$lt": MAX_RETRIES},
    }).to_list(100)

    if not pending:
        return

    async with aiohttp.ClientSession() as session:
        for delivery in pending:
            success = await send_webhook(session, delivery)

            if success:
                await db.webhook_deliveries.update_one(
                    {"_id": delivery["_id"]},
                    {"$set": {
                        "status": "delivered",
                        "deliveredAt": datetime.now(timezone.utc),
                    }, "$inc": {"attempts": 1}},
                )
            else:
                attempts = delivery.get("attempts", 0) + 1
                new_status = "failed" if attempts >= MAX_RETRIES else "pending"
                await db.webhook_deliveries.update_one(
                    {"_id": delivery["_id"]},
                    {"$set": {
                        "status": new_status,
                        "lastAttempt": datetime.now(timezone.utc),
                    }, "$inc": {"attempts": 1}},
                )

                if new_status == "pending":
                    # Exponential backoff
                    delay = INITIAL_RETRY_DELAY * (2 ** attempts)
                    await asyncio.sleep(min(delay, 60))


async def redeliver_failed():
    """Retry failed deliveries that have automatic redelivery enabled."""
    failed = await db.webhook_deliveries.find({
        "status": "failed",
    }).to_list(50)

    for delivery in failed:
        webhook = await db.webhooks.find_one({"_id": delivery["webhookId"]})
        if webhook and webhook.get("automaticRedelivery"):
            await db.webhook_deliveries.update_one(
                {"_id": delivery["_id"]},
                {"$set": {"status": "pending", "attempts": 0}},
            )


async def run_webhook_worker():
    """Main loop - runs continuously, same as BeamPay webhook_worker.py."""
    logger.info("Webhook worker started")
    cycle = 0
    while True:
        try:
            await process_pending_deliveries()
            cycle += 1
            if cycle % 30 == 0:  # Every 5 minutes
                await redeliver_failed()
        except Exception as e:
            logger.error(f"Webhook worker error: {e}", exc_info=True)
        await asyncio.sleep(10)
