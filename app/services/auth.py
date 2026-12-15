"""
Authentication - API keys (same pattern as BeamPay) + JWT for user sessions.
"""
import secrets
import hashlib
import hmac
import bcrypt
from datetime import datetime, timedelta, timezone
from typing import Optional
from fastapi import Depends, HTTPException, Security
from fastapi.security import APIKeyHeader, HTTPBearer, HTTPAuthorizationCredentials
from jose import JWTError, jwt
from app.config import SECRET_KEY, ALGORITHM, ACCESS_TOKEN_EXPIRE_MINUTES
from app.db import db

# API Key auth (same as BeamPay)
API_KEY_NAME = "Authorization"
api_key_header = APIKeyHeader(name=API_KEY_NAME, auto_error=False)

# Bearer auth
bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode(), hashed.encode())


def create_api_key() -> str:
    return f"bps_{secrets.token_hex(32)}"


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def compute_webhook_signature(secret: str, payload: bytes) -> str:
    return hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()


async def get_api_key_or_token(
    api_key: Optional[str] = Security(api_key_header),
    bearer: Optional[HTTPAuthorizationCredentials] = Security(bearer_scheme),
):
    """Authenticate via API key (token xxx) or Bearer JWT."""
    # Try API key first: "token <api_key>"
    if api_key:
        key_value = api_key
        if api_key.lower().startswith("token "):
            key_value = api_key[6:]
        key_doc = await db.api_keys.find_one({"key": key_value})
        if key_doc:
            return {
                "userId": key_doc["userId"],
                "keyId": key_doc["_id"],
                "permissions": key_doc.get("permissions", []),
                "type": "apikey",
            }

    # Try Bearer JWT
    if bearer:
        try:
            payload = jwt.decode(bearer.credentials, SECRET_KEY, algorithms=[ALGORITHM])
            user_id = payload.get("sub")
            if user_id:
                return {"userId": user_id, "permissions": ["all"], "type": "jwt"}
        except JWTError:
            pass

    raise HTTPException(status_code=401, detail="Unauthorized. Provide API key or Bearer token.")


async def require_auth(auth=Depends(get_api_key_or_token)):
    """Require a user session on routes without an API key permission."""
    if auth["type"] != "jwt":
        raise HTTPException(status_code=403, detail="User session required")
    return auth


# Invoice permissions
def require_store_permission(permission: str):
    """Check the API key permission and the owner's access to the store."""
    async def check(store_id: str, auth=Depends(get_api_key_or_token)):
        if auth["type"] == "jwt":
            return auth

        # Unscoped permissions apply to the key owner's stores.
        permissions = auth["permissions"]
        if not isinstance(permissions, list) or (
            permission not in permissions and f"{permission}:{store_id}" not in permissions
        ):
            raise HTTPException(status_code=403, detail="Permission denied")

        store = await db.stores.find_one({"_id": store_id, "ownerId": auth["userId"]})
        if not store:
            raise HTTPException(status_code=403, detail="Permission denied")
        return auth

    return check


can_view_invoices = require_store_permission("btcpay.store.canviewinvoices")
can_create_invoice = require_store_permission("btcpay.store.cancreateinvoice")


async def get_user_from_auth(auth=Depends(require_auth)):
    user = await db.users.find_one({"_id": auth["userId"]})
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    return user
