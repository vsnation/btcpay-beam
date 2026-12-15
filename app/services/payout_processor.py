"""
Payout processor - sends approved payouts via BEAM wallet.
Same pattern as BeamPay process_payments.py withdrawal processing.
"""
import asyncio
import logging
from datetime import datetime, timezone
from app.db import db
from app.services.beam_client import beam_api, BeamConnectionError, BeamAPIError
from app.config import GROTH_PER_BEAM, DEFAULT_FEE_GROTH

logger = logging.getLogger(__name__)


async def process_payouts():
    """Find approved payouts and send them."""
    payouts = await db.payouts.find({"status": "AwaitingPayment"}).to_list(50)

    for payout in payouts:
        destination = payout["destination"]
        amount_groth = payout["amountGroth"]

        try:
            # Validate address
            validation = beam_api.validate_address(destination)
            if not validation.get("is_valid"):
                await db.payouts.update_one(
                    {"_id": payout["_id"]},
                    {"$set": {"status": "Cancelled", "error": "Invalid address"}},
                )
                logger.warning(f"Payout {payout['_id']} cancelled: invalid address")
                continue

            # Determine fee
            address_type = validation.get("type", "regular")
            fee = DEFAULT_FEE_GROTH
            if address_type not in ("regular", "regular_new"):
                fee = 1_100_000

            # Mark as in progress -- only if it is still waiting, so a payout
            # cancelled since we read it is never sent.
            claimed = await db.payouts.update_one(
                {"_id": payout["_id"], "status": "AwaitingPayment"},
                {"$set": {"status": "InProgress"}},
            )
            if claimed.modified_count == 0:
                continue

            # Send transaction
            result = beam_api.tx_send(
                value=amount_groth,
                fee=fee,
                receiver=destination,
                comment=f"BeamPayServer payout {payout['_id']}",
            )

            tx_id = result.get("txId") if isinstance(result, dict) else result

            await db.payouts.update_one(
                {"_id": payout["_id"]},
                {"$set": {
                    "status": "Completed",
                    "paymentTxId": tx_id,
                    "completedAt": datetime.now(timezone.utc),
                }},
            )
            logger.info(f"Payout {payout['_id']} sent: {amount_groth/GROTH_PER_BEAM} BEAM -> {destination[:16]}...")

        except BeamAPIError as e:
            await db.payouts.update_one(
                {"_id": payout["_id"]},
                {"$set": {"status": "AwaitingPayment", "error": str(e)}},
            )
            logger.error(f"Payout {payout['_id']} failed: {e}")
        except BeamConnectionError:
            logger.warning("BEAM wallet unavailable - skipping payouts")
            break


async def run_payout_processor():
    """Main loop."""
    logger.info("Payout processor started")
    while True:
        try:
            await process_payouts()
        except Exception as e:
            logger.error(f"Payout processor error: {e}", exc_info=True)
        await asyncio.sleep(15)
