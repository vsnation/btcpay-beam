from fastapi import APIRouter
from app.services.beam_client import beam_api, BeamConnectionError
from app.config import BEAM_NETWORK

router = APIRouter(tags=["Health"])

VERSION = "1.0.0"


@router.get("/api/v1/health")
async def health():
    try:
        status = beam_api.wallet_status()
        synced = True
    except (BeamConnectionError, Exception):
        status = None
        synced = False
    return {
        "synchronized": synced,
        "network": BEAM_NETWORK,
    }


@router.get("/api/v1/server/info")
async def server_info():
    wallet_connected = False
    synced_height = None
    try:
        status = beam_api.wallet_status()
        wallet_connected = True
        synced_height = status.get("current_height")
    except (BeamConnectionError, Exception):
        pass
    return {
        "version": VERSION,
        "network": BEAM_NETWORK,
        "walletConnected": wallet_connected,
        "syncedHeight": synced_height,
        "supportedPaymentMethods": ["BEAM"],
    }
