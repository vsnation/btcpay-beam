from motor.motor_asyncio import AsyncIOMotorClient
from urllib.parse import urlparse
from app.config import DATABASE_URL

client = AsyncIOMotorClient(DATABASE_URL)
parsed_url = urlparse(DATABASE_URL)
db_name = parsed_url.path.lstrip("/") or "beampay_server"
db = client[db_name]


async def create_indexes():
    await db.stores.create_index("ownerId")
    await db.api_keys.create_index("key", unique=True)
    await db.api_keys.create_index("userId")
    await db.invoices.create_index([("storeId", 1), ("status", 1)])
    await db.invoices.create_index("checkoutAddress")
    await db.invoices.create_index("orderId")
    await db.invoices.create_index([("createdTime", -1)])
    await db.invoices.create_index("expirationTime")
    await db.payments.create_index("invoiceId")
    await db.payments.create_index("txId", unique=True, sparse=True)
    await db.webhooks.create_index("storeId")
    await db.webhook_deliveries.create_index([("webhookId", 1), ("timestamp", -1)])
    await db.payment_requests.create_index("storeId")
    await db.pull_payments.create_index("storeId")
    await db.payouts.create_index("pullPaymentId")
    await db.users.create_index("email", unique=True)
    await db.notifications.create_index([("userId", 1), ("createdTime", -1)])
