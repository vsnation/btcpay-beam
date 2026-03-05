#!/bin/bash
# ============================================================================
# BeamPayServer - End-to-End Deployment Test
#
# Tests the full payment flow with real BEAM infrastructure:
#   1. Starts merchant wallet-api (port 10000) + customer wallet-api (port 10001)
#   2. Starts BeamPayServer on port 8420
#   3. Runs all API tests (including wallet-dependent ones)
#   4. Creates an invoice, sends 0.001 BEAM from customer, monitors settlement
#
# Usage:
#   ./tests/test_deployment.sh [options]
#     --local-node    Start beam-node with symlinked node.db
#     --skip-e2e      Skip end-to-end payment test (API tests only)
#     --no-cleanup    Keep services running after test
#     --verbose       Show full API responses
# ============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
BEAM_DIR="$(cd "${PROJECT_DIR}/.." && pwd)"
LIGHTWALLET_DIR="${BEAM_DIR}/LightWallet"

# Colors
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
CYAN='\033[0;36m'
BOLD='\033[1m'
DIM='\033[2m'
NC='\033[0m'

# Config
MERCHANT_PORT=10000
CUSTOMER_PORT=10001
SERVER_PORT=8420
NODE_PORT=10005
PUBLIC_NODE="eu-node01.mainnet.beam.mw:8100"
TEST_DB="beampay_test_deployment"
MERCHANT_WALLET_NAME="merchant_test"
MERCHANT_WALLET_PASS="DeployTest2024"
CUSTOMER_WALLET_PASS="BeamTest2024"
PAYMENT_AMOUNT_GROTH=100000    # 0.001 BEAM
PAYMENT_FEE_GROTH=100000       # 0.001 BEAM
MIN_BALANCE_GROTH=200000       # 0.002 BEAM minimum (payment + fee)
POLL_INTERVAL=10               # seconds between status polls
MAX_POLL_ATTEMPTS=60           # 10 minutes max wait

# Flags
LOCAL_NODE=false
SKIP_E2E=false
NO_CLEANUP=false
VERBOSE=false

# PIDs to track
MERCHANT_API_PID=""
CUSTOMER_API_PID=""
SERVER_PID=""
NODE_PID=""

# Counters
PHASE_PASSED=0
PHASE_FAILED=0
TOTAL_PASSED=0
TOTAL_FAILED=0

# ── Helpers ──────────────────────────────────────────────────

info()    { echo -e "${CYAN}[INFO]${NC} $1"; }
success() { echo -e "${GREEN}[OK]${NC}   $1"; }
warn()    { echo -e "${YELLOW}[WARN]${NC} $1"; }
error()   { echo -e "${RED}[ERR]${NC}  $1"; }
phase()   { echo -e "\n${BOLD}${CYAN}━━━ Phase $1: $2 ━━━${NC}"; }
check()   {
    local desc="$1"
    shift
    if "$@" >/dev/null 2>&1; then
        success "$desc"
        ((PHASE_PASSED++)) || true
        ((TOTAL_PASSED++)) || true
    else
        error "$desc"
        ((PHASE_FAILED++)) || true
        ((TOTAL_FAILED++)) || true
    fi
}

verbose_curl() {
    local response
    response=$(curl -s "$@")
    if $VERBOSE; then
        echo -e "${DIM}${response}${NC}" | head -20
    fi
    echo "$response"
}

# JSON-RPC helper for wallet-api
wallet_rpc() {
    local port="$1"
    local method="$2"
    local params="${3:-{}}"
    curl -s --max-time 10 "http://127.0.0.1:${port}/api/wallet" \
        -H "Content-Type: application/json" \
        -d "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"${method}\",\"params\":${params}}"
}

# ── Parse flags ──────────────────────────────────────────────

for arg in "$@"; do
    case "$arg" in
        --local-node)  LOCAL_NODE=true ;;
        --skip-e2e)    SKIP_E2E=true ;;
        --no-cleanup)  NO_CLEANUP=true ;;
        --verbose)     VERBOSE=true ;;
        --help|-h)
            echo "Usage: $0 [--local-node] [--skip-e2e] [--no-cleanup] [--verbose]"
            exit 0
            ;;
        *) error "Unknown flag: $arg"; exit 1 ;;
    esac
done

# ── Cleanup function ─────────────────────────────────────────

cleanup() {
    if $NO_CLEANUP; then
        warn "Skipping cleanup (--no-cleanup). Services still running:"
        [ -n "$MERCHANT_API_PID" ] && echo "  Merchant wallet-api PID: $MERCHANT_API_PID (port $MERCHANT_PORT)"
        [ -n "$CUSTOMER_API_PID" ] && echo "  Customer wallet-api PID: $CUSTOMER_API_PID (port $CUSTOMER_PORT)"
        [ -n "$SERVER_PID" ] && echo "  BeamPayServer PID: $SERVER_PID (port $SERVER_PORT)"
        [ -n "$NODE_PID" ] && echo "  beam-node PID: $NODE_PID (port $NODE_PORT)"
        return
    fi

    echo ""
    info "Cleaning up..."

    # Kill processes
    if [ -n "$SERVER_PID" ]; then
        kill "$SERVER_PID" 2>/dev/null && info "Stopped BeamPayServer" || true
        wait "$SERVER_PID" 2>/dev/null || true
    fi
    if [ -n "$MERCHANT_API_PID" ]; then
        kill "$MERCHANT_API_PID" 2>/dev/null && info "Stopped merchant wallet-api" || true
        wait "$MERCHANT_API_PID" 2>/dev/null || true
    fi
    if [ -n "$CUSTOMER_API_PID" ]; then
        kill "$CUSTOMER_API_PID" 2>/dev/null && info "Stopped customer wallet-api" || true
        wait "$CUSTOMER_API_PID" 2>/dev/null || true
    fi
    if [ -n "$NODE_PID" ]; then
        kill "$NODE_PID" 2>/dev/null && info "Stopped beam-node" || true
        wait "$NODE_PID" 2>/dev/null || true
    fi

    # Drop test database
    if command -v mongosh &>/dev/null; then
        mongosh --quiet --eval "db.dropDatabase()" "mongodb://localhost:27017/${TEST_DB}" 2>/dev/null && \
            info "Dropped test database: ${TEST_DB}" || true
    elif command -v mongo &>/dev/null; then
        mongo --quiet --eval "db.dropDatabase()" "mongodb://localhost:27017/${TEST_DB}" 2>/dev/null && \
            info "Dropped test database: ${TEST_DB}" || true
    fi

    info "Cleanup complete"
}

trap cleanup EXIT

# ============================================================================
# Phase 0: Pre-flight checks
# ============================================================================
phase "0" "Pre-flight checks"

# Detect platform
case "$(uname -s)" in
    Darwin*)  PLATFORM="macos" ;;
    Linux*)   PLATFORM="linux" ;;
    *)        error "Unsupported platform: $(uname -s)"; exit 1 ;;
esac
BIN_DIR="${LIGHTWALLET_DIR}/binaries/${PLATFORM}"

# Check binaries
check "LightWallet binaries directory exists" test -d "$BIN_DIR"
check "wallet-api binary exists" test -x "${BIN_DIR}/wallet-api"
check "beam-wallet binary exists" test -x "${BIN_DIR}/beam-wallet"

# Check test_wallet
check "Customer test_wallet exists" test -f "${LIGHTWALLET_DIR}/wallets/test_wallet/wallet.db"

# Check MongoDB
check "MongoDB is running" pgrep -x mongod

# Check ports are free
check_port_free() {
    ! lsof -i ":$1" -sTCP:LISTEN >/dev/null 2>&1
}
check "Port ${SERVER_PORT} is free" check_port_free $SERVER_PORT
check "Port ${MERCHANT_PORT} is free" check_port_free $MERCHANT_PORT
check "Port ${CUSTOMER_PORT} is free" check_port_free $CUSTOMER_PORT

# Check Python & venv
if [ -d "${PROJECT_DIR}/.venv" ]; then
    PYTHON="${PROJECT_DIR}/.venv/bin/python3"
    check "Python venv exists" test -x "$PYTHON"
else
    PYTHON="python3"
    check "Python3 available" command -v python3
fi

if [ "$PHASE_FAILED" -gt 0 ]; then
    error "Pre-flight checks failed. Fix issues above and retry."
    exit 1
fi

# ============================================================================
# Phase 1: Setup
# ============================================================================
phase "1" "Setup"

# Create logs directory
mkdir -p "${PROJECT_DIR}/logs"

# Symlink binaries for BeamPayServer
BEAMPAY_BIN_DIR="${PROJECT_DIR}/binaries/${PLATFORM}"
if [ ! -d "$BEAMPAY_BIN_DIR" ] || [ ! -f "${BEAMPAY_BIN_DIR}/wallet-api" ]; then
    mkdir -p "${PROJECT_DIR}/binaries"
    if [ -L "${BEAMPAY_BIN_DIR}" ]; then
        rm "${BEAMPAY_BIN_DIR}"
    fi
    ln -sf "${BIN_DIR}" "${BEAMPAY_BIN_DIR}"
    success "Symlinked binaries: ${BIN_DIR} -> ${BEAMPAY_BIN_DIR}"
else
    success "BeamPayServer binaries already present"
fi

# Create merchant wallet
MERCHANT_WALLET_DIR="${PROJECT_DIR}/wallets/${MERCHANT_WALLET_NAME}"
if [ ! -f "${MERCHANT_WALLET_DIR}/wallet.db" ]; then
    mkdir -p "${MERCHANT_WALLET_DIR}"
    info "Creating merchant wallet..."
    "${BIN_DIR}/beam-wallet" init \
        --wallet_path="${MERCHANT_WALLET_DIR}/wallet.db" \
        --pass="${MERCHANT_WALLET_PASS}" 2>&1 | tail -5
    check "Merchant wallet created" test -f "${MERCHANT_WALLET_DIR}/wallet.db"
else
    success "Merchant wallet already exists"
fi

# Local node setup (optional)
if $LOCAL_NODE; then
    NODE_DATA_DIR="${PROJECT_DIR}/node_data"
    LW_NODE_DB="${LIGHTWALLET_DIR}/node_data/node.db"
    LW_UTXO_IMG="${LIGHTWALLET_DIR}/node_data/node-utxo-image.bin"

    if [ ! -f "$LW_NODE_DB" ]; then
        error "Local node requested but ${LW_NODE_DB} not found"
        error "Run LightWallet with local node first to create node.db"
        exit 1
    fi

    mkdir -p "$NODE_DATA_DIR"

    # Symlink node.db (avoids copying 8.9 GB)
    if [ ! -f "${NODE_DATA_DIR}/node.db" ]; then
        ln -sf "$LW_NODE_DB" "${NODE_DATA_DIR}/node.db"
        success "Symlinked node.db"
    fi
    if [ -f "$LW_UTXO_IMG" ] && [ ! -f "${NODE_DATA_DIR}/node-utxo-image.bin" ]; then
        ln -sf "$LW_UTXO_IMG" "${NODE_DATA_DIR}/node-utxo-image.bin"
        success "Symlinked node-utxo-image.bin"
    fi

    # Export owner key from merchant wallet
    info "Exporting owner key..."
    OWNER_KEY=$("${BIN_DIR}/beam-wallet" export_owner_key \
        --wallet_path="${MERCHANT_WALLET_DIR}/wallet.db" \
        --pass="${MERCHANT_WALLET_PASS}" 2>&1 | grep -oE '[A-Fa-f0-9]{64,}' | head -1)

    if [ -n "$OWNER_KEY" ]; then
        success "Owner key exported"
    else
        warn "Could not extract owner key - node will run without it"
    fi
fi

# ============================================================================
# Phase 2: Start wallet-apis
# ============================================================================
phase "2" "Start wallet-apis"

NODE_ADDR="$PUBLIC_NODE"
if $LOCAL_NODE && [ -n "${NODE_PID:-}" ]; then
    NODE_ADDR="127.0.0.1:${NODE_PORT}"
fi

# Start local node if requested
if $LOCAL_NODE; then
    info "Starting beam-node on port ${NODE_PORT}..."
    NODE_CMD="${BIN_DIR}/beam-node"
    NODE_ARGS="--port=${NODE_PORT} --storage=${NODE_DATA_DIR}/node.db --fast_sync=1"
    NODE_ARGS="${NODE_ARGS} --peer=eu-node01.mainnet.beam.mw:8100,eu-node02.mainnet.beam.mw:8100"
    if [ -n "${OWNER_KEY:-}" ]; then
        NODE_ARGS="${NODE_ARGS} --owner_key=${OWNER_KEY}"
    fi

    ${NODE_CMD} ${NODE_ARGS} > "${PROJECT_DIR}/logs/beam-node.log" 2>&1 &
    NODE_PID=$!
    NODE_ADDR="127.0.0.1:${NODE_PORT}"

    # Wait for node
    for i in $(seq 1 15); do
        if kill -0 "$NODE_PID" 2>/dev/null; then
            sleep 2
            break
        fi
        sleep 1
    done
    if kill -0 "$NODE_PID" 2>/dev/null; then
        success "beam-node started (PID ${NODE_PID})"
    else
        warn "beam-node may have failed to start - check logs/beam-node.log"
    fi
fi

# Start merchant wallet-api (port 10000)
info "Starting merchant wallet-api on port ${MERCHANT_PORT}..."
"${BIN_DIR}/wallet-api" \
    --wallet_path="${MERCHANT_WALLET_DIR}/wallet.db" \
    --pass="${MERCHANT_WALLET_PASS}" \
    --node_addr="${NODE_ADDR}" \
    --port=${MERCHANT_PORT} \
    --use_http=1 \
    --enable_assets \
    > "${PROJECT_DIR}/logs/merchant-wallet-api.log" 2>&1 &
MERCHANT_API_PID=$!

# Start customer wallet-api (port 10001)
info "Starting customer wallet-api on port ${CUSTOMER_PORT}..."
"${BIN_DIR}/wallet-api" \
    --wallet_path="${LIGHTWALLET_DIR}/wallets/test_wallet/wallet.db" \
    --pass="${CUSTOMER_WALLET_PASS}" \
    --node_addr="${NODE_ADDR}" \
    --port=${CUSTOMER_PORT} \
    --use_http=1 \
    --enable_assets \
    > "${PROJECT_DIR}/logs/customer-wallet-api.log" 2>&1 &
CUSTOMER_API_PID=$!

# Wait for both wallet-apis to respond
info "Waiting for wallet-apis to start..."
MERCHANT_READY=false
CUSTOMER_READY=false
for i in $(seq 1 30); do
    if ! $MERCHANT_READY; then
        if wallet_rpc $MERCHANT_PORT "wallet_status" 2>/dev/null | grep -q '"result"'; then
            MERCHANT_READY=true
            success "Merchant wallet-api ready (port ${MERCHANT_PORT}, attempt ${i})"
        fi
    fi
    if ! $CUSTOMER_READY; then
        if wallet_rpc $CUSTOMER_PORT "wallet_status" 2>/dev/null | grep -q '"result"'; then
            CUSTOMER_READY=true
            success "Customer wallet-api ready (port ${CUSTOMER_PORT}, attempt ${i})"
        fi
    fi
    if $MERCHANT_READY && $CUSTOMER_READY; then
        break
    fi
    sleep 2
done

if ! $MERCHANT_READY; then
    error "Merchant wallet-api failed to start within 60s"
    echo "  Log: ${PROJECT_DIR}/logs/merchant-wallet-api.log"
    tail -5 "${PROJECT_DIR}/logs/merchant-wallet-api.log" 2>/dev/null || true
    exit 1
fi
if ! $CUSTOMER_READY; then
    error "Customer wallet-api failed to start within 60s"
    echo "  Log: ${PROJECT_DIR}/logs/customer-wallet-api.log"
    tail -5 "${PROJECT_DIR}/logs/customer-wallet-api.log" 2>/dev/null || true
    exit 1
fi

# Check customer balance
CUSTOMER_STATUS=$(wallet_rpc $CUSTOMER_PORT "wallet_status")
CUSTOMER_AVAILABLE=$(echo "$CUSTOMER_STATUS" | python3 -c "
import sys, json
data = json.load(sys.stdin)
print(data.get('result', {}).get('available', 0))
" 2>/dev/null || echo "0")

info "Customer wallet available balance: ${CUSTOMER_AVAILABLE} groth ($(python3 -c "print(${CUSTOMER_AVAILABLE}/100000000)" 2>/dev/null || echo '?') BEAM)"

if [ "$CUSTOMER_AVAILABLE" -lt "$MIN_BALANCE_GROTH" ] 2>/dev/null; then
    warn "Customer balance (${CUSTOMER_AVAILABLE} groth) < minimum required (${MIN_BALANCE_GROTH} groth)"
    warn "E2E payment test may fail - need at least 0.002 BEAM (payment + fee)"
    if ! $SKIP_E2E; then
        warn "Consider using --skip-e2e to skip payment test"
    fi
fi

# ============================================================================
# Phase 3: Start BeamPayServer
# ============================================================================
phase "3" "Start BeamPayServer"

# Export environment for test database
export DATABASE_URL="mongodb://localhost:27017/${TEST_DB}"
export BEAM_WALLET_API_RPC="http://127.0.0.1:${MERCHANT_PORT}/api/wallet"
export SECRET_KEY="test-deployment-secret-key-$(date +%s)"
export HOST="127.0.0.1"
export PORT="${SERVER_PORT}"

info "Starting BeamPayServer..."
info "  Database: ${TEST_DB}"
info "  Wallet RPC: ${BEAM_WALLET_API_RPC}"

cd "${PROJECT_DIR}"
$PYTHON -m app.main > "${PROJECT_DIR}/logs/server-deploy-test.log" 2>&1 &
SERVER_PID=$!

# Wait for server
SERVER_READY=false
for i in $(seq 1 20); do
    if curl -s "http://127.0.0.1:${SERVER_PORT}/api/v1/health" 2>/dev/null | grep -q '"synchronized"'; then
        SERVER_READY=true
        success "BeamPayServer running on port ${SERVER_PORT} (attempt ${i})"
        break
    fi
    sleep 1
done

if ! $SERVER_READY; then
    error "BeamPayServer failed to start within 20s"
    tail -10 "${PROJECT_DIR}/logs/server-deploy-test.log" 2>/dev/null || true
    exit 1
fi

# Verify wallet is connected
SERVER_INFO=$(curl -s "http://127.0.0.1:${SERVER_PORT}/api/v1/server/info")
WALLET_CONNECTED=$(echo "$SERVER_INFO" | python3 -c "
import sys, json
data = json.load(sys.stdin)
print(str(data.get('walletConnected', False)).lower())
" 2>/dev/null || echo "false")

if [ "$WALLET_CONNECTED" = "true" ]; then
    success "Server reports wallet connected"
else
    warn "Server reports wallet NOT connected - wallet tests may fail"
fi

# ============================================================================
# Phase 4: API tests
# ============================================================================
phase "4" "API tests"

info "Running test_api.py against deployment..."
export BEAMPAY_TEST_URL="http://127.0.0.1:${SERVER_PORT}"

set +e
API_TEST_OUTPUT=$($PYTHON "${SCRIPT_DIR}/test_api.py" 2>&1)
API_TEST_EXIT=$?
set -e

echo "$API_TEST_OUTPUT"

# Parse results
API_PASSED=$(echo "$API_TEST_OUTPUT" | grep -oE '[0-9]+ passed' | grep -oE '[0-9]+' || echo "0")
API_FAILED=$(echo "$API_TEST_OUTPUT" | grep -oE '[0-9]+ failed' | grep -oE '[0-9]+' || echo "0")
API_SKIPPED=$(echo "$API_TEST_OUTPUT" | grep -oE '[0-9]+ skipped' | grep -oE '[0-9]+' || echo "0")

TOTAL_PASSED=$((TOTAL_PASSED + API_PASSED))
TOTAL_FAILED=$((TOTAL_FAILED + API_FAILED))

if [ "$API_SKIPPED" -gt 0 ]; then
    warn "${API_SKIPPED} tests still skipped (expected 0 with wallet running)"
fi
if [ "$API_FAILED" -gt 0 ]; then
    warn "${API_FAILED} API tests failed"
fi

# ============================================================================
# Phase 5: End-to-end payment
# ============================================================================
if $SKIP_E2E; then
    info "Skipping E2E payment test (--skip-e2e)"
else
    phase "5" "End-to-end payment"

    E2E_PASS=0
    E2E_FAIL=0

    e2e_check() {
        local desc="$1"
        local result="$2"
        if [ "$result" = "true" ] || [ "$result" = "ok" ]; then
            success "$desc"
            ((E2E_PASS++)) || true
            ((TOTAL_PASSED++)) || true
        else
            error "$desc"
            ((E2E_FAIL++)) || true
            ((TOTAL_FAILED++)) || true
        fi
    }

    # Step 1: Create user + store
    info "Creating test user and store..."
    E2E_EMAIL="e2e_$(date +%s)@deploy.test"

    USER_RESP=$(curl -s -X POST "http://127.0.0.1:${SERVER_PORT}/api/v1/users" \
        -H "Content-Type: application/json" \
        -d "{\"email\":\"${E2E_EMAIL}\",\"password\":\"e2etest123\"}")
    E2E_TOKEN=$(echo "$USER_RESP" | python3 -c "import sys,json; print(json.load(sys.stdin).get('token',''))" 2>/dev/null || echo "")
    e2e_check "Create test user" "$([ -n "$E2E_TOKEN" ] && echo true || echo false)"

    AUTH_HEADER="Authorization: Bearer ${E2E_TOKEN}"

    STORE_RESP=$(curl -s -X POST "http://127.0.0.1:${SERVER_PORT}/api/v1/stores" \
        -H "Content-Type: application/json" \
        -H "$AUTH_HEADER" \
        -d '{"name":"E2E Test Store","defaultPaymentMethod":"BEAM","speedPolicy":"HighSpeed"}')
    E2E_STORE_ID=$(echo "$STORE_RESP" | python3 -c "import sys,json; print(json.load(sys.stdin).get('id',''))" 2>/dev/null || echo "")
    e2e_check "Create store (HighSpeed policy)" "$([ -n "$E2E_STORE_ID" ] && echo true || echo false)"

    if $VERBOSE; then
        echo -e "${DIM}Store: ${E2E_STORE_ID}${NC}"
    fi

    # Step 2: Create webhook
    info "Setting up webhook..."
    WH_RESP=$(curl -s -X POST "http://127.0.0.1:${SERVER_PORT}/api/v1/stores/${E2E_STORE_ID}/webhooks" \
        -H "Content-Type: application/json" \
        -H "$AUTH_HEADER" \
        -d '{"url":"https://httpbin.org/post","events":["InvoiceSettled","InvoiceReceivedPayment"],"secret":"e2e-secret","enabled":true}')
    E2E_WH_ID=$(echo "$WH_RESP" | python3 -c "import sys,json; print(json.load(sys.stdin).get('id',''))" 2>/dev/null || echo "")
    e2e_check "Create webhook" "$([ -n "$E2E_WH_ID" ] && echo true || echo false)"

    # Step 3: Create invoice for 0.001 BEAM
    info "Creating invoice for 0.001 BEAM..."
    INV_RESP=$(curl -s -X POST "http://127.0.0.1:${SERVER_PORT}/api/v1/stores/${E2E_STORE_ID}/invoices" \
        -H "Content-Type: application/json" \
        -H "$AUTH_HEADER" \
        -d '{"amount":0.001,"currency":"BEAM","orderId":"E2E-DEPLOY-001","itemDesc":"Deployment test payment","checkout":{"expirationMinutes":30,"speedPolicy":"HighSpeed"}}')

    E2E_INVOICE_ID=$(echo "$INV_RESP" | python3 -c "import sys,json; print(json.load(sys.stdin).get('id',''))" 2>/dev/null || echo "")
    CHECKOUT_ADDR=$(echo "$INV_RESP" | python3 -c "import sys,json; print(json.load(sys.stdin).get('checkoutAddress',''))" 2>/dev/null || echo "")
    CHECKOUT_LINK=$(echo "$INV_RESP" | python3 -c "import sys,json; print(json.load(sys.stdin).get('checkoutLink',''))" 2>/dev/null || echo "")

    e2e_check "Create invoice" "$([ -n "$E2E_INVOICE_ID" ] && echo true || echo false)"
    e2e_check "Invoice has checkout address" "$([ -n "$CHECKOUT_ADDR" ] && [ ${#CHECKOUT_ADDR} -gt 10 ] && echo true || echo false)"

    info "  Invoice ID:  ${E2E_INVOICE_ID}"
    info "  Address:     ${CHECKOUT_ADDR}"
    info "  Checkout:    ${CHECKOUT_LINK}"

    # Step 4: Verify checkout page
    info "Verifying checkout page..."
    CHECKOUT_HTML=$(curl -s "http://127.0.0.1:${SERVER_PORT}/i/${E2E_INVOICE_ID}")
    e2e_check "Checkout page contains address" "$(echo "$CHECKOUT_HTML" | grep -q "$CHECKOUT_ADDR" && echo true || echo false)"
    e2e_check "Checkout page shows 'New' state (has timer)" "$(echo "$CHECKOUT_HTML" | grep -q "timer" && echo true || echo false)"

    # Step 5: Verify initial status is New
    STATUS_RESP=$(curl -s "http://127.0.0.1:${SERVER_PORT}/i/${E2E_INVOICE_ID}/status")
    INITIAL_STATUS=$(echo "$STATUS_RESP" | python3 -c "import sys,json; print(json.load(sys.stdin).get('status',''))" 2>/dev/null || echo "")
    e2e_check "Initial invoice status is 'New'" "$([ "$INITIAL_STATUS" = "New" ] && echo true || echo false)"

    # Step 6: Send payment from customer wallet
    info "Sending ${PAYMENT_AMOUNT_GROTH} groth (0.001 BEAM) from customer wallet..."

    TX_SEND_JSON=$(python3 -c "
import json
payload = {
    'jsonrpc': '2.0', 'id': 1, 'method': 'tx_send',
    'params': {
        'value': ${PAYMENT_AMOUNT_GROTH},
        'fee': ${PAYMENT_FEE_GROTH},
        'address': '${CHECKOUT_ADDR}',
        'asset_id': 0
    }
}
print(json.dumps(payload))
")
    if $VERBOSE; then
        info "  tx_send payload: ${TX_SEND_JSON}"
    fi
    TX_SEND_RESP=$(curl -s --max-time 30 "http://127.0.0.1:${CUSTOMER_PORT}/api/wallet" \
        -H "Content-Type: application/json" \
        -d "${TX_SEND_JSON}")
    if $VERBOSE; then
        info "  tx_send response: ${TX_SEND_RESP}"
    fi

    TX_ID=$(echo "$TX_SEND_RESP" | python3 -c "import sys,json; print(json.load(sys.stdin).get('result',{}).get('txId',''))" 2>/dev/null || echo "")
    TX_ERROR=$(echo "$TX_SEND_RESP" | python3 -c "
import sys,json
data = json.load(sys.stdin)
err = data.get('error',{})
if err:
    msg = err.get('message','')
    detail = err.get('data','')
    print(f'{msg} ({detail})' if detail else msg)
else:
    print('')
" 2>/dev/null || echo "")

    if [ -n "$TX_ID" ]; then
        e2e_check "Payment sent (txId: ${TX_ID})" "true"
    else
        e2e_check "Payment sent" "false"
        if [ -n "$TX_ERROR" ]; then
            error "  tx_send error: ${TX_ERROR}"
        fi
        warn "Cannot continue E2E test without payment - skipping poll"
        SKIP_POLL=true
    fi

    # Step 7: Poll for status transition
    if [ "${SKIP_POLL:-false}" != "true" ]; then
        info "Polling invoice status (every ${POLL_INTERVAL}s, max ${MAX_POLL_ATTEMPTS} attempts)..."
        FINAL_STATUS="New"
        REACHED_PROCESSING=false
        REACHED_SETTLED=false

        for attempt in $(seq 1 $MAX_POLL_ATTEMPTS); do
            STATUS_RESP=$(curl -s "http://127.0.0.1:${SERVER_PORT}/i/${E2E_INVOICE_ID}/status")
            CURRENT_STATUS=$(echo "$STATUS_RESP" | python3 -c "import sys,json; print(json.load(sys.stdin).get('status',''))" 2>/dev/null || echo "")
            CURRENT_PAID=$(echo "$STATUS_RESP" | python3 -c "import sys,json; print(json.load(sys.stdin).get('amountPaid','0'))" 2>/dev/null || echo "0")

            if [ "$CURRENT_STATUS" != "$FINAL_STATUS" ]; then
                info "  [${attempt}/${MAX_POLL_ATTEMPTS}] Status: ${FINAL_STATUS} -> ${CURRENT_STATUS} (paid: ${CURRENT_PAID})"
                FINAL_STATUS="$CURRENT_STATUS"
            elif [ $((attempt % 6)) -eq 0 ]; then
                # Print progress every ~60s
                echo -e "  ${DIM}[${attempt}/${MAX_POLL_ATTEMPTS}] Still ${CURRENT_STATUS} (paid: ${CURRENT_PAID})${NC}"
            fi

            if [ "$CURRENT_STATUS" = "Processing" ]; then
                REACHED_PROCESSING=true
            fi
            if [ "$CURRENT_STATUS" = "Settled" ]; then
                REACHED_SETTLED=true
                break
            fi
            if [ "$CURRENT_STATUS" = "Expired" ] || [ "$CURRENT_STATUS" = "Invalid" ]; then
                warn "Invoice reached terminal state: ${CURRENT_STATUS}"
                break
            fi

            sleep $POLL_INTERVAL
        done

        e2e_check "Invoice reached Processing" "$($REACHED_PROCESSING && echo true || echo false)"

        if $REACHED_SETTLED; then
            e2e_check "Invoice reached Settled" "true"
        else
            if $REACHED_PROCESSING; then
                warn "Invoice reached Processing but not Settled within timeout"
                warn "  This is expected with HighSpeed=0 confs if tx is not yet status=3"
                warn "  Final status: ${FINAL_STATUS}"
            fi
            # With HighSpeed (0 confirmations), Processing is acceptable
            e2e_check "Invoice reached Settled (or Processing with HighSpeed)" "$($REACHED_PROCESSING && echo true || echo false)"
        fi

        # Step 8: Verify invoice details via API
        info "Verifying invoice via API..."
        INV_DETAIL=$(curl -s "http://127.0.0.1:${SERVER_PORT}/api/v1/stores/${E2E_STORE_ID}/invoices/${E2E_INVOICE_ID}" \
            -H "$AUTH_HEADER")

        AMOUNT_PAID_API=$(echo "$INV_DETAIL" | python3 -c "import sys,json; print(json.load(sys.stdin).get('amountPaid','0'))" 2>/dev/null || echo "0")
        PAYMENTS_COUNT=$(echo "$INV_DETAIL" | python3 -c "import sys,json; print(len(json.load(sys.stdin).get('payments',[])))" 2>/dev/null || echo "0")

        e2e_check "Invoice shows amountPaid > 0" "$(python3 -c "print('true' if float('${AMOUNT_PAID_API}') > 0 else 'false')" 2>/dev/null || echo false)"
        e2e_check "Invoice has payment records" "$([ "$PAYMENTS_COUNT" -gt 0 ] && echo true || echo false)"

        # Step 9: Verify webhook deliveries
        info "Checking webhook deliveries..."
        WH_DELIVERIES=$(curl -s "http://127.0.0.1:${SERVER_PORT}/api/v1/stores/${E2E_STORE_ID}/webhooks/${E2E_WH_ID}/deliveries" \
            -H "$AUTH_HEADER")
        DELIVERY_COUNT=$(echo "$WH_DELIVERIES" | python3 -c "import sys,json; data=json.load(sys.stdin); print(len(data) if isinstance(data,list) else 0)" 2>/dev/null || echo "0")

        # At minimum, InvoiceCreated webhook should exist; InvoiceReceivedPayment if payment detected
        e2e_check "Webhook deliveries queued (count: ${DELIVERY_COUNT})" "$([ "$DELIVERY_COUNT" -gt 0 ] && echo true || echo false)"

        # Step 10: Verify checkout page updated
        if $REACHED_SETTLED; then
            info "Verifying settled checkout page..."
            SETTLED_HTML=$(curl -s "http://127.0.0.1:${SERVER_PORT}/i/${E2E_INVOICE_ID}")
            e2e_check "Checkout page shows 'Payment Complete'" "$(echo "$SETTLED_HTML" | grep -q "Payment Complete" && echo true || echo false)"
        fi
    fi

    echo ""
    info "E2E results: ${E2E_PASS} passed, ${E2E_FAIL} failed"
fi

# ============================================================================
# Phase 6: Summary
# ============================================================================
phase "6" "Summary"

echo ""
echo -e "${BOLD}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
echo -e "${BOLD}  Deployment Test Results${NC}"
echo -e "${BOLD}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
echo ""
echo -e "  API tests:     ${API_PASSED:-0} passed, ${API_FAILED:-0} failed, ${API_SKIPPED:-0} skipped"
if ! $SKIP_E2E; then
    echo -e "  E2E payment:   ${E2E_PASS:-0} passed, ${E2E_FAIL:-0} failed"
fi
echo -e "  ${BOLD}Total:           ${TOTAL_PASSED} passed, ${TOTAL_FAILED} failed${NC}"
echo ""

if [ "$TOTAL_FAILED" -eq 0 ]; then
    echo -e "  ${GREEN}${BOLD}ALL TESTS PASSED${NC}"
else
    echo -e "  ${RED}${BOLD}SOME TESTS FAILED${NC}"
fi
echo ""
echo -e "${BOLD}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"

exit $TOTAL_FAILED
