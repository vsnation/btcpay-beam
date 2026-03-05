from fastapi import APIRouter, HTTPException, Depends
from datetime import datetime, timezone
from bson import ObjectId
from app.db import db
from app.models.schemas import CreateUserRequest, LoginRequest, UserResponse
from app.services.auth import (
    hash_password, verify_password, create_access_token,
    require_auth, get_user_from_auth,
)

router = APIRouter(prefix="/api/v1", tags=["Users"])


@router.post("/users")
async def create_user(req: CreateUserRequest):
    existing = await db.users.find_one({"email": req.email})
    if existing:
        raise HTTPException(status_code=409, detail="Email already registered")

    user_id = str(ObjectId())
    user_doc = {
        "_id": user_id,
        "email": req.email,
        "passwordHash": hash_password(req.password),
        "roles": ["ServerAdmin"],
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
