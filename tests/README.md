# BeamPayServer Tests

## Test Suite Overview

| Test | Type | What it tests |
|------|------|---------------|
| `test_api.py` | Unit/Integration | All 45 BTCPay Greenfield API endpoints |
| `test_deployment.sh` | E2E Deployment | Full payment flow with real BEAM wallets |

## Quick Start

```bash
# API tests only (server must be running)
python3 tests/test_api.py

# Full deployment test (starts everything automatically)
./tests/test_deployment.sh

# Or via deploy.sh wrapper
./deploy.sh deploy-test
```

## test_api.py

Tests all BTCPay Greenfield-compatible API endpoints:

- **Health & Server Info** - `/api/v1/health`, `/api/v1/server/info`
- **Users** - Create, login, get current user
- **API Keys** - Create, get current key
- **Stores** - CRUD operations
- **Invoices** - Create, get, list, filter, update metadata, payment methods, checkout page
- **Webhooks** - CRUD + delivery listing
- **Payment Requests** - CRUD + pay
- **Pull Payments** - Create, payouts, approve/cancel
- **Wallet** - Info, address, transactions, UTXOs
- **Notifications** - List
- **Invoice Lifecycle** - Status transitions (Invalid, cannot re-settle)

When wallet-api is not running, 12 wallet-dependent tests are skipped. The deployment test ensures all 45 pass.

```bash
# Override server URL
BEAMPAY_TEST_URL=http://localhost:8420 python3 tests/test_api.py
```

## test_deployment.sh

End-to-end deployment test that starts real BEAM infrastructure and tests a complete payment flow.

### Architecture

Two wallet-api instances sharing a public BEAM node:

| Role | Wallet | Port | Purpose |
|------|--------|------|---------|
| Merchant | `BeamPayServer/wallets/merchant_test/wallet.db` | 10000 | Receives payments (BeamPayServer) |
| Customer | `LightWallet/wallets/test_wallet/wallet.db` | 10001 | Sends payment to invoice |

### Prerequisites

- BEAM binaries at `LightWallet/binaries/macos/` (wallet-api, beam-wallet)
- Customer test wallet at `LightWallet/wallets/test_wallet/wallet.db` (password: `BeamTest2024`)
- MongoDB running locally
- Ports 8420, 10000, 10001 free
- Python venv with dependencies installed (`pip install -r requirements.txt`)
- Customer wallet balance >= 0.002 BEAM (0.001 payment + 0.001 fee)

### Phases

| Phase | Description |
|-------|-------------|
| 0 | **Pre-flight** - Check binaries, wallet, MongoDB, free ports |
| 1 | **Setup** - Symlink binaries, create merchant wallet |
| 2 | **Start wallet-apis** - Merchant (10000) + Customer (10001), verify connectivity |
| 3 | **Start BeamPayServer** - Separate test database, verify health |
| 4 | **API tests** - Run test_api.py (all 45 tests, 0 skipped) |
| 5 | **E2E payment** - Create invoice, send BEAM, poll for settlement |
| 6 | **Summary** - Results + cleanup |

### E2E Payment Flow

1. Create user + store (HighSpeed = 0 confirmations)
2. Create webhook for InvoiceSettled/InvoiceReceivedPayment events
3. Create invoice for 0.001 BEAM
4. Verify checkout page HTML shows address and "New" status
5. Send 0.001 BEAM from customer wallet via `tx_send` JSON-RPC
6. Poll `/i/{id}/status` every 10s for up to 10 minutes
7. Assert status reaches Processing or Settled
8. Verify invoice API shows amountPaid > 0 and payment records
9. Verify webhook deliveries queued
10. Verify checkout page shows "Payment Complete" after settlement

### Flags

```
./tests/test_deployment.sh [options]
  --local-node    Symlink node.db from LightWallet + start beam-node on port 10005
  --skip-e2e      Skip payment test (API tests only - useful for quick validation)
  --no-cleanup    Keep services running after test (for debugging)
  --verbose       Show full API responses
```

### Cleanup

On exit (success or failure), the script:
- Kills all started processes (wallet-api x2, BeamPayServer, beam-node)
- Drops the test database (`beampay_test_deployment`)
- Use `--no-cleanup` to keep services running for manual inspection

### Expected Timing

- Setup + wallet start: ~30-60 seconds
- API tests: ~10 seconds
- Payment detection: ~1-5 minutes (depends on BEAM block time ~60s + monitor poll 10s)
- Total: ~2-7 minutes

### Troubleshooting

**Wallet-api won't start:**
Check logs at `logs/merchant-wallet-api.log` or `logs/customer-wallet-api.log`.
Common issues: wrong password, wallet.db locked by another process, node unreachable.

**Customer balance too low:**
The test wallet needs >= 0.002 BEAM. Send BEAM to the test wallet address, or use `--skip-e2e`.

**Invoice stays "New":**
The invoice monitor polls every 10s. Check `logs/server-deploy-test.log` for monitor errors.
The wallet must receive the tx from the node - this requires ~1 block confirmation.

**Ports in use:**
Kill existing processes on ports 8420, 10000, 10001:
```bash
lsof -ti :8420 | xargs kill 2>/dev/null
lsof -ti :10000 | xargs kill 2>/dev/null
lsof -ti :10001 | xargs kill 2>/dev/null
```

### Exit Codes

- `0` - All tests passed
- Non-zero - Number of failed tests (capped at 255)
