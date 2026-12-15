from typing import Optional
from fastapi import APIRouter, HTTPException, Depends, Security
from fastapi.security import HTTPAuthorizationCredentials
from datetime import datetime, timezone
from bson import ObjectId
from pymongo.errors import DuplicateKeyError
from app.db import db
from app.models.schemas import CreateUserRequest, LoginRequest, UserResponse
from app.services.auth import (
    hash_password, verify_password, create_access_token,
    get_api_key_or_token, require_server_admin, get_user_from_auth,
    api_key_header, bearer_scheme, SERVER_ADMIN,
)

router = APIRouter(prefix="/api/v1", tags=["Users"])


async def _claim_first_admin() -> bool:
    """True for exactly one caller, and only while the server has no users.

    The marker document makes the claim atomic: two sign-ups racing on a fresh
    server cannot both become admin.
    """
    if await db.users.count_documents({}, limit=1):
        return False
    try:
        await db.settings.insert_one({"_id": "first_admin_claimed", "at": datetime.now(timezone.utc)})
        return True
    except DuplicateKeyError:
        return False


@router.post("/users")
async def create_user(
    req: CreateUserRequest,
    api_key: Optional[str] = Security(api_key_header),
    bearer: Optional[HTTPAuthorizationCredentials] = Security(bearer_scheme),
):
    """The first account on a new server becomes its admin. After that only an
    admin can add users, and they are store users, not admins.

    Every store shares the server's one BEAM wallet, so open sign-up with admin
    rights let anyone on the internet spend it.
    """
    existing = await db.users.find_one({"email": req.email})
    if existing:
        raise HTTPException(status_code=409, detail="Email already registered")

    if await _claim_first_admin():
        roles = [SERVER_ADMIN]
    else:
        if not api_key and not bearer:
            raise HTTPException(status_code=403, detail="Registration is closed. Ask the server admin for an account.")
        auth = await get_api_key_or_token(api_key, bearer)
        if auth["type"] != "jwt":
            raise HTTPException(status_code=403, detail="User session required")
        await require_server_admin(auth)
        roles = []

    user_id = str(ObjectId())
    user_doc = {
        "_id": user_id,
        "email": req.email,
        "passwordHash": hash_password(req.password),
        "roles": roles,
        "created": datetime.now(timezone.utc),
    }
    await db.users.insert_one(user_doc)
    token = create_access_token({"sub": user_id})
    return {"id": user_id, "email": req.email, "token": token}


@router.post("/api-keys/authorize")
async def login(req: LoginRequest):
    user = await db.users.find_one({"email": req.email})
    if not user or not verify_password(req.password, user["passwordHash"]):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    token = create_access_token({"sub": user["_id"]})
    return {"token": token, "userId": user["_id"]}


@router.get("/users/me")
async def get_current_user(user=Depends(get_user_from_auth)):
    return {
        "id": user["_id"],
        "email": user["email"],
        "created": user["created"],
        "roles": user.get("roles", []),
    }
