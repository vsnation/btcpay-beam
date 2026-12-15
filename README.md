# BeamPayServer

BTCPay-compatible payment processor for **BEAM Privacy** blockchain.

Drop-in replacement for BTCPay Server. Ecommerce integrations (WooCommerce, Shopify, PrestaShop) that already support BTCPay can accept BEAM payments by changing the server URL.

## One-Click Deployment

```bash
git clone <repo-url> BeamPayServer
cd BeamPayServer
./deploy.sh
```

The script will:
1. Detect your platform (Linux/macOS/Windows)
2. Download BEAM wallet binaries (wallet-api + beam-wallet v7.5.13882)
3. Install Python dependencies
4. Start MongoDB
5. Create or restore a BEAM wallet
6. Start wallet-api (connects to BEAM mainnet)
7. Start BeamPayServer on port 8420

## Manual Setup

### Prerequisites

- Python 3.10+
- MongoDB 6+ (or Docker)
- curl

### Step-by-step

```bash
# 1. Install dependencies
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 2. Download BEAM binaries
mkdir -p binaries/macos && cd binaries/macos
curl -L https://github.com/BeamMW/beam/releases/download/beam-7.5.13882/mac-wallet-api-7.5.13882.tar.gz | tar xz
curl -L https://github.com/BeamMW/beam/releases/download/beam-7.5.13882/mac-beam-wallet-cli-7.5.13882.tar.gz | tar xz
chmod +x wallet-api beam-wallet
cd ../..

# 3. Create wallet
mkdir -p wallets/beampay
./binaries/macos/beam-wallet init --wallet_path="wallets/beampay/wallet.db" --pass="YourPassword"
# SAVE YOUR SEED PHRASE!

# 4. Start wallet-api
./binaries/macos/wallet-api \
    --wallet_path="wallets/beampay/wallet.db" \
    --pass="YourPassword" \
    --node_addr="eu-node01.mainnet.beam.mw:8100" \
    --port=10000 --use_http=1 --enable_assets &

# 5. Configure
cp .env.example .env
# Edit .env with your SECRET_KEY

# 6. Start server
python3 -m app.main
```

### Linux binaries

Replace `mac-` with `linux-` in the download URLs above.

## Commands

```bash
./deploy.sh              # Full setup (first run)
./deploy.sh start        # Start all services
./deploy.sh stop         # Stop all services
./deploy.sh restart      # Restart everything
./deploy.sh status       # Show service status
./deploy.sh test         # Run test suite
./deploy.sh wallet-create    # Create new wallet
./deploy.sh wallet-restore   # Restore from seed phrase
./deploy.sh logs         # Tail log files
./deploy.sh help         # Show all commands
```

## API Endpoints

All endpoints follow BTCPay Server Greenfield API v1:

| Endpoint | Description |
|----------|-------------|
| `GET /api/v1/health` | Health check |
| `GET /api/v1/server/info` | Server info, wallet status |
| `POST /api/v1/users` | Create user (the first account becomes the server admin; after that only an admin can add users) |
| `POST /api/v1/api-keys` | Create API key |
| `POST /api/v1/stores` | Create store |
| `POST /api/v1/stores/{id}/invoices` | Create invoice |
| `GET /api/v1/stores/{id}/invoices` | List invoices |
| `POST /api/v1/stores/{id}/webhooks` | Create webhook |
| `POST /api/v1/stores/{id}/payment-requests` | Payment requests |
| `POST /api/v1/stores/{id}/pull-payments` | Pull payments |
| `GET /api/v1/stores/{id}/payment-methods/BEAM/wallet` | Wallet info |
| `GET /i/{invoice_id}` | Checkout page |

Full API docs: `http://localhost:8420/docs`

## Ecommerce Integration

### WooCommerce

1. Copy `plugins/woocommerce/beampay-server.php` to your WordPress `wp-content/plugins/` directory
2. Activate the plugin in WordPress admin
3. Go to WooCommerce > Settings > Payments > BeamPayServer
4. Enter your BeamPayServer URL and API key
5. Done - BEAM payments appear at checkout

### Shopify

See `plugins/shopify/README.md` for Shopify integration guide.

### Any BTCPay-compatible integration

Change the BTCPay Server URL to your BeamPayServer URL. The API is compatible.

## Architecture

```
BeamPayServer
├── app/
│   ├── main.py              # FastAPI app + background workers
│   ├── config.py            # Environment config
│   ├── db.py                # MongoDB connection
│   ├── routes/              # API endpoints (BTCPay Greenfield compatible)
│   │   ├── invoices.py      # Invoice CRUD + payment methods
│   │   ├── stores.py        # Store management
│   │   ├── webhooks.py      # Webhook management
│   │   ├── checkout.py      # Public checkout page (BTCPay UI)
│   │   └── ...
│   ├── services/
│   │   ├── beam_client.py   # BEAM wallet JSON-RPC client
│   │   ├── invoice_monitor.py   # Payment detection daemon
│   │   ├── webhook_worker.py    # Webhook delivery daemon
│   │   ├── payout_processor.py  # Payout sending daemon
│   │   └── auth.py          # JWT + API key authentication
│   └── models/
│       └── schemas.py       # Pydantic models
├── deploy.sh                # One-click deployment
├── binaries/                # BEAM wallet binaries (auto-downloaded)
├── wallets/                 # Wallet databases
├── plugins/                 # Ecommerce plugins
│   ├── woocommerce/         # WooCommerce gateway
│   └── shopify/             # Shopify integration
└── tests/
    └── test_api.py          # Full API test suite
```

## Configuration

| Variable | Default | Description |
|----------|---------|-------------|
| `DATABASE_URL` | `mongodb://localhost:27017/beampay_server` | MongoDB connection |
| `BEAM_WALLET_API_RPC` | `http://127.0.0.1:10000/api/wallet` | BEAM wallet-api URL |
| `SECRET_KEY` | (random) | JWT signing key |
| `HOST` | `0.0.0.0` | Server bind address |
| `PORT` | `8420` | Server port |
| `BEAM_NETWORK` | `mainnet` | BEAM network |

## Docker

```bash
docker-compose up -d
```

Note: You still need to run wallet-api on the host (or use `host.docker.internal`).

## BEAM Mainnet Nodes

```
eu-node01.mainnet.beam.mw:8100
eu-node02.mainnet.beam.mw:8100
us-node01.mainnet.beam.mw:8100
us-node02.mainnet.beam.mw:8100
ap-node01.mainnet.beam.mw:8100
```

## Ports

| Service | Port | Description |
|---------|------|-------------|
| BeamPayServer | 8420 | HTTP API + checkout pages |
| wallet-api | 10000 | BEAM wallet JSON-RPC |
| MongoDB | 27017 | Database |
