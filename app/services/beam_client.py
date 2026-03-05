"""
BEAM Wallet API client - reuses the same patterns from BeamPay/lib/beam.py
"""
import requests
import json
import logging
import time
from typing import Optional, Dict, Any
from functools import wraps
from app.config import BEAM_WALLET_API_RPC

logger = logging.getLogger(__name__)


class BeamAPIError(Exception):
    def __init__(self, code: int, message: str, method: str = ""):
        self.code = code
        self.message = message
        self.method = method
        super().__init__(f"Beam API Error [{method}] Code {code}: {message}")


class BeamConnectionError(Exception):
    pass


def retry_on_failure(max_retries: int = 3, delay: float = 1.0):
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            last_exception = None
            for attempt in range(max_retries):
                try:
                    return func(*args, **kwargs)
                except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as e:
                    last_exception = e
                    if attempt < max_retries - 1:
                        sleep_time = delay * (2 ** attempt)
                        logger.debug(f"Beam wallet not reachable, retry {attempt + 1}/{max_retries} in {sleep_time}s")
                        time.sleep(sleep_time)
                except BeamAPIError:
                    raise
            raise BeamConnectionError(f"Beam wallet unavailable at {BEAM_WALLET_API_RPC}")
        return wrapper
    return decorator


class BEAMWalletAPI:
    DEFAULT_TIMEOUT = 30
    MAX_RETRIES = 3

    def __init__(self, api_url: str = None, timeout: int = DEFAULT_TIMEOUT):
        self.api_url = api_url or BEAM_WALLET_API_RPC
        self.timeout = timeout
        self.headers = {"Content-Type": "application/json"}
        self._request_id = 0

    def _get_request_id(self) -> int:
        self._request_id += 1
        return self._request_id

    @retry_on_failure(max_retries=3, delay=1.0)
    def _post(self, method: str, params: Optional[Dict] = None) -> Any:
        payload = {
            "jsonrpc": "2.0",
            "id": self._get_request_id(),
            "method": method,
            "params": params or {},
        }
        try:
            response = requests.post(
                self.api_url,
                headers=self.headers,
                data=json.dumps(payload),
                timeout=self.timeout,
            )
            response.raise_for_status()
            result = response.json()

            if "error" in result:
                error = result["error"]
                raise BeamAPIError(
                    code=error.get("code", -1),
                    message=error.get("message", "Unknown error"),
                    method=method,
                )

            if "result" in result:
                return result["result"]
            elif "assets" in result:
                return result["assets"]
            return result

        except requests.exceptions.Timeout:
            logger.error(f"Beam API timeout for method: {method}")
            raise BeamConnectionError(f"Request timeout for {method}")
        except requests.exceptions.RequestException as e:
            logger.debug(f"Beam API request failed for {method}: {e}")
            raise

    def wallet_status(self):
        return self._post("wallet_status")

    def create_address(self, label=None, wallet_type="regular", expiration="never"):
        params = {}
        if wallet_type:
            params["type"] = wallet_type
        if label:
            params["comment"] = label
        if expiration:
            params["expiration"] = expiration
        return self._post("create_address", params)

    def validate_address(self, address: str):
        return self._post("validate_address", {"address": address})

    def tx_send(self, value: int, fee: int, receiver: str, sender: str = None,
                comment: str = None, asset_id: int = 0, offline: bool = False):
        params = {
            "value": value,
            "address": receiver,
            "asset_id": asset_id,
            "fee": fee,
        }
        if comment:
            params["comment"] = comment
        if sender:
            params["from"] = sender
        if offline:
            params["offline"] = offline
        return self._post("tx_send", params)

    def tx_status(self, tx_id: str):
        return self._post("tx_status", {"txId": tx_id})

    def tx_list(self, count: int = 100, skip: int = 0, filter_data=None):
        params = {"count": count, "skip": skip}
        if filter_data:
            params["filter"] = filter_data
        return self._post("tx_list", params)

    def tx_cancel(self, tx_id: str):
        return self._post("tx_cancel", {"txId": tx_id})

    def get_utxo(self, count=0, skip=0, sort_field="amount", sort_direction="asc", filter_data=None):
        params = {
            "count": count,
            "skip": skip,
            "sort": {"field": sort_field, "direction": sort_direction},
        }
        if filter_data is not None:
            params["assets"] = True
            params["filter"] = filter_data
        return self._post("get_utxo", params)

    def get_asset_info(self, asset_id: int):
        return self._post("get_asset_info", {"asset_id": asset_id})

    def assets_list(self, refresh: bool = False):
        return self._post("assets_list", {"refresh": refresh})

    def addr_list(self, own: bool = True):
        return self._post("addr_list", {"own": own})

    def delete_address(self, address: str):
        return self._post("delete_address", {"address": address})

    def block_details(self, height: int):
        return self._post("block_details", {"height": height})

    def is_connected(self) -> bool:
        try:
            status = self.wallet_status()
            return status is not None
        except Exception:
            return False


# Global instance
beam_api = BEAMWalletAPI()
