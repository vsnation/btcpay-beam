import os
from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL", "mongodb://localhost:27017/beampay_server")
BEAM_WALLET_API_RPC = os.getenv("BEAM_WALLET_API_RPC", "http://127.0.0.1:10000/api/wallet")
HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "8420"))
SECRET_KEY = os.getenv("SECRET_KEY", "change-me-to-a-random-secret")
BEAM_NETWORK = os.getenv("BEAM_NETWORK", "mainnet")
BEAM_EXPLORER_URL = os.getenv("BEAM_EXPLORER_URL", "https://explorer.0xmx.net/api")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

# BEAM constants
BEAM_ASSET_ID = 0
BEAM_DECIMALS = 8
GROTH_PER_BEAM = 100_000_000
DEFAULT_FEE_GROTH = 100_000  # 0.001 BEAM

# Invoice defaults
INVOICE_EXPIRATION_MINUTES = 15
INVOICE_MONITORING_SECONDS = 10
SPEED_POLICY_DEFAULT = "MediumSpeed"  # LowSpeed=6conf, MediumSpeed=2conf, HighSpeed=0conf

# JWT
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7  # 7 days
ALGORITHM = "HS256"
