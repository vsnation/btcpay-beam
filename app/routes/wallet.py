"""
Store Wallet endpoints - BTCPay compatible.
Provides wallet balance, send, receive, and UTXO management.
"""
from fastapi import APIRouter, HTTPException, Depends
from app.db import db
from app.models.schemas import WalletSendRequest
from app.services.auth import require_admin_store
from app.services.beam_client import beam_api, BeamConnectionError, BeamAPIError
from app.config import GROTH_PER_BEAM, DEFAULT_FEE_GROTH

router = APIRouter(prefix="/api/v1", tags=["Store Wallet"])


@router.get("/stores/{store_id}/payment-methods/BEAM/wallet")
async def get_wallet_info(store_id: str, auth=Depends(require_admin_store)):
    try:
        status = beam_api.wallet_status()
    except BeamConnectionError:
        raise HTTPException(status_code=503, detail="BEAM wallet unavailable")

    available = status.get("available", 0)
    receiving = status.get("receiving", 0)
    sending = status.get("sending", 0)
    maturing = status.get("maturing", 0)

    return {
        "storeId": store_id,
        "paymentMethod": "BEAM",
        "balance": available / GROTH_PER_BEAM,
        "balanceGroth": available,
        "receiving": receiving / GROTH_PER_BEAM,
        "sending": sending / GROTH_PER_BEAM,
        "maturing": maturing / GROTH_PER_BEAM,
        "currentHeight": status.get("current_height"),
    }


@router.get("/stores/{store_id}/payment-methods/BEAM/wallet/address")
async def get_receive_address(store_id: str, auth=Depends(require_admin_store)):
    try:
        address = beam_api.create_address(label=f"store:{store_id}", wallet_type="regular")
    except BeamConnectionError:
        raise HTTPException(status_code=503, detail="BEAM wallet unavailable")
    return {"address": address, "paymentMethod": "BEAM"}


@router.post("/stores/{store_id}/payment-methods/BEAM/wallet/send")
async def wallet_send(store_id: str, req: WalletSendRequest, auth=Depends(require_admin_store)):
    """Send BEAM from the store wallet."""
    try:
        validation = beam_api.validate_address(req.destination)
        if not validation.get("is_valid"):
            raise HTTPException(status_code=400, detail="Invalid BEAM address")

        address_type = validation.get("type", "regular")
        fee = DEFAULT_FEE_GROTH
        if address_type not in ("regular", "regular_new"):
            fee = 1_100_000  # 0.011 BEAM for offline addresses

        amount_groth = int(req.amount * GROTH_PER_BEAM)

        result = beam_api.tx_send(
            value=amount_groth,
            fee=fee,
            receiver=req.destination,
            comment=req.comment or f"BeamPayServer store:{store_id}",
            asset_id=req.assetId,
        )
        return {
            "txId": result.get("txId") if isinstance(result, dict) else result,
            "amount": req.amount,
            "destination": req.destination,
            "fee": fee / GROTH_PER_BEAM,
        }
    except BeamAPIError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except BeamConnectionError:
        raise HTTPException(status_code=503, detail="BEAM wallet unavailable")


@router.get("/stores/{store_id}/payment-methods/BEAM/wallet/transactions")
async def wallet_transactions(store_id: str, count: int = 50, skip: int = 0, auth=Depends(require_admin_store)):
    try:
        txs = beam_api.tx_list(count=count, skip=skip)
    except BeamConnectionError:
        raise HTTPException(status_code=503, detail="BEAM wallet unavailable")

    result = []
    for tx in (txs if isinstance(txs, list) else []):
        result.append({
            "txId": tx.get("txId"),
            "status": tx.get("status"),
            "statusString": tx.get("status_string", ""),
            "amount": tx.get("value", 0) / GROTH_PER_BEAM,
            "fee": tx.get("fee", 0) / GROTH_PER_BEAM,
            "sender": tx.get("sender", ""),
            "receiver": tx.get("receiver", ""),
            "comment": tx.get("comment", ""),
            "assetId": tx.get("asset_id", 0),
            "height": tx.get("height"),
            "confirmations": tx.get("confirmations", 0),
            "createTime": tx.get("create_time"),
            "kernel": tx.get("kernel", ""),
        })
    return result


@router.get("/stores/{store_id}/payment-methods/BEAM/wallet/utxos")
async def wallet_utxos(store_id: str, auth=Depends(require_admin_store)):
    try:
        utxos = beam_api.get_utxo(count=100)
    except BeamConnectionError:
        raise HTTPException(status_code=503, detail="BEAM wallet unavailable")
    return utxos if isinstance(utxos, list) else []
