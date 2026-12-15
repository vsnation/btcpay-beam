"""
BeamPayServer - BTCPay-compatible payment processor for BEAM Privacy blockchain.

Drop-in replacement for BTCPay Server. Ecommerce integrations that already support
BTCPay (WooCommerce, Shopify, PrestaShop, etc.) can integrate BEAM payments by
just changing the server URL.
"""
import asyncio
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config import HOST, PORT, SECRET_KEY
from app.db import create_indexes
from app.routes import health, users, api_keys, stores, invoices, webhooks
from app.routes import payment_requests, pull_payments, wallet, notifications, checkout
from app.services.invoice_monitor import run_invoice_monitor
from app.services.webhook_worker import run_webhook_worker
from app.services.payout_processor import run_payout_processor
from app.services.payment_request_monitor import run_payment_request_monitor

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# Background tasks
background_tasks = []


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    logger.info("BeamPayServer starting...")
    # Logins are JWTs signed with SECRET_KEY. With the published placeholder anyone
    # can sign a token for any account, so refuse to run rather than run open.
    if not SECRET_KEY or SECRET_KEY == "change-me-to-a-random-secret" or len(SECRET_KEY) < 32:
        raise RuntimeError(
            "SECRET_KEY is missing, the placeholder, or shorter than 32 characters. "
            "Set it in .env, e.g. SECRET_KEY=$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
        )
    await create_indexes()

    # Start background workers (same pattern as BeamPay daemons)
    background_tasks.append(asyncio.create_task(run_invoice_monitor()))
    background_tasks.append(asyncio.create_task(run_webhook_worker()))
    background_tasks.append(asyncio.create_task(run_payout_processor()))
    background_tasks.append(asyncio.create_task(run_payment_request_monitor()))
    logger.info("Background workers started")

    yield

    # Shutdown
    logger.info("Shutting down background workers...")
    for task in background_tasks:
        task.cancel()
    await asyncio.gather(*background_tasks, return_exceptions=True)
    logger.info("BeamPayServer stopped")


app = FastAPI(
    title="BeamPayServer",
    description="BTCPay-compatible payment processor for BEAM Privacy blockchain",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount all route modules (BTCPay Greenfield API compatible)
app.include_router(health.router)
app.include_router(users.router)
app.include_router(api_keys.router)
app.include_router(stores.router)
app.include_router(invoices.router)
app.include_router(webhooks.router)
app.include_router(payment_requests.router)
app.include_router(pull_payments.router)
app.include_router(wallet.router)
app.include_router(notifications.router)
app.include_router(checkout.router)


@app.get("/")
async def root():
    return {
        "name": "BeamPayServer",
        "version": "1.0.0",
        "description": "BTCPay-compatible payment processor for BEAM Privacy",
        "docs": "/docs",
        "api": "/api/v1",
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=HOST, port=PORT)
