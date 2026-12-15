#!/bin/bash
# ============================================================================
# BeamPayServer - One-Click Deployment Script
# BTCPay-compatible payment processor for BEAM Privacy blockchain
# ============================================================================
set -e

BEAM_VERSION="7.5.13882"
RELEASE_TAG="beam-${BEAM_VERSION}"
GITHUB_BASE="https://github.com/BeamMW/beam/releases/download/${RELEASE_TAG}"

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BINARIES_DIR="${SCRIPT_DIR}/binaries"
WALLETS_DIR="${SCRIPT_DIR}/wallets"
LOGS_DIR="${SCRIPT_DIR}/logs"
DATA_DIR="${SCRIPT_DIR}/data"

# Colors
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

# PID files
WALLET_API_PID="${SCRIPT_DIR}/.wallet_api.pid"
SERVER_PID="${SCRIPT_DIR}/.server.pid"
MONGO_PID="${SCRIPT_DIR}/.mongo.pid"
NODE_PID_FILE="${SCRIPT_DIR}/.node.pid"
BEAM_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
LIGHTWALLET_DIR="${BEAM_DIR}/LightWallet"

info()    { echo -e "${CYAN}[INFO]${NC} $1"; }
success() { echo -e "${GREEN}[OK]${NC}   $1"; }
warn()    { echo -e "${YELLOW}[WARN]${NC} $1"; }
error()   { echo -e "${RED}[ERR]${NC}  $1"; }

# ──────────────────────────────────────────────────────────────
# Platform detection
# ──────────────────────────────────────────────────────────────
detect_platform() {
    case "$(uname -s)" in
        Linux*)   PLATFORM="linux" ;;
        Darwin*)  PLATFORM="macos" ;;
        CYGWIN*|MINGW*|MSYS*) PLATFORM="windows" ;;
        *)        error "Unsupported platform: $(uname -s)"; exit 1 ;;
    esac
    info "Platform: ${PLATFORM}"
}

# ──────────────────────────────────────────────────────────────
# Download BEAM binaries
# ──────────────────────────────────────────────────────────────
download_binaries() {
    local bin_dir="${BINARIES_DIR}/${PLATFORM}"
    mkdir -p "${bin_dir}"

    case "${PLATFORM}" in
        linux)
            WALLET_API_URL="${GITHUB_BASE}/linux-wallet-api-${BEAM_VERSION}.tar.gz"
            WALLET_CLI_URL="${GITHUB_BASE}/linux-beam-wallet-cli-${BEAM_VERSION}.tar.gz"
            ;;
        macos)
            WALLET_API_URL="${GITHUB_BASE}/mac-wallet-api-${BEAM_VERSION}.tar.gz"
            WALLET_CLI_URL="${GITHUB_BASE}/mac-beam-wallet-cli-${BEAM_VERSION}.tar.gz"
            ;;
        windows)
            WALLET_API_URL="${GITHUB_BASE}/windows-wallet-api-${BEAM_VERSION}.zip"
            WALLET_CLI_URL="${GITHUB_BASE}/windows-beam-wallet-cli-${BEAM_VERSION}.zip"
            ;;
    esac

    # Check if already downloaded
    if [ -f "${bin_dir}/wallet-api" ] || [ -f "${bin_dir}/wallet-api.exe" ]; then
        success "BEAM binaries already present"
        return
    fi

    info "Downloading BEAM wallet-api v${BEAM_VERSION}..."
    cd "${bin_dir}"

    if [ "${PLATFORM}" = "windows" ]; then
        curl -L -o wallet-api.zip "${WALLET_API_URL}" 2>/dev/null
        unzip -o wallet-api.zip 2>/dev/null && rm -f wallet-api.zip
        curl -L -o beam-wallet.zip "${WALLET_CLI_URL}" 2>/dev/null
        unzip -o beam-wallet.zip 2>/dev/null && rm -f beam-wallet.zip
    else
        curl -L "${WALLET_API_URL}" 2>/dev/null | tar xz 2>/dev/null
        curl -L "${WALLET_CLI_URL}" 2>/dev/null | tar xz 2>/dev/null
        chmod +x wallet-api beam-wallet 2>/dev/null || true
    fi

    cd "${SCRIPT_DIR}"

    if [ -f "${bin_dir}/wallet-api" ] || [ -f "${bin_dir}/wallet-api.exe" ]; then
        success "BEAM binaries downloaded"
    else
        error "Failed to download BEAM binaries"
        error "Please download manually from: ${WALLET_API_URL}"
        exit 1
    fi
}

# ──────────────────────────────────────────────────────────────
# Check/install dependencies
# ──────────────────────────────────────────────────────────────
check_dependencies() {
    info "Checking dependencies..."

    # Python
    if command -v python3 &>/dev/null; then
        success "Python3: $(python3 --version)"
    else
        error "Python3 not found. Install Python 3.10+"
        exit 1
    fi

    # pip
    if python3 -m pip --version &>/dev/null; then
        success "pip available"
    else
        error "pip not found"
        exit 1
    fi

    # MongoDB
    if command -v mongod &>/dev/null; then
        success "MongoDB: $(mongod --version 2>/dev/null | head -1)"
    elif command -v docker &>/dev/null; then
        warn "MongoDB not found locally, will use Docker"
        MONGO_VIA_DOCKER=1
    else
        error "MongoDB not found. Install MongoDB or Docker."
        error "  macOS:  brew install mongodb-community"
        error "  Linux:  sudo apt install mongodb"
        error "  Docker: docker run -d -p 127.0.0.1:27017:27017 mongo:7"
        exit 1
    fi

    # curl
    if ! command -v curl &>/dev/null; then
        error "curl not found"; exit 1
    fi
}

# ──────────────────────────────────────────────────────────────
# Setup Python virtual environment
# ──────────────────────────────────────────────────────────────
setup_python() {
    if [ ! -d "${SCRIPT_DIR}/.venv" ]; then
        info "Creating Python virtual environment..."
        python3 -m venv "${SCRIPT_DIR}/.venv"
    fi

    source "${SCRIPT_DIR}/.venv/bin/activate"
    info "Installing Python dependencies..."
    pip install -q -r "${SCRIPT_DIR}/requirements.txt" 2>/dev/null
    success "Python dependencies installed"
}

# ──────────────────────────────────────────────────────────────
# Setup .env
# ──────────────────────────────────────────────────────────────
setup_env() {
    if [ ! -f "${SCRIPT_DIR}/.env" ]; then
        info "Creating .env file..."
        local secret_key=$(python3 -c "import secrets; print(secrets.token_hex(32))")
        cat > "${SCRIPT_DIR}/.env" << EOF
DATABASE_URL=mongodb://localhost:27017/beampay_server
BEAM_WALLET_API_RPC=http://127.0.0.1:10000/api/wallet
SECRET_KEY=${secret_key}
HOST=0.0.0.0
PORT=8420
BEAM_NETWORK=mainnet
EOF
        success ".env created with random SECRET_KEY"
    else
        success ".env already exists"
    fi
}

# ──────────────────────────────────────────────────────────────
# Wallet management
# ──────────────────────────────────────────────────────────────
create_wallet() {
    local wallet_name="${1:-beampay}"
    local wallet_dir="${WALLETS_DIR}/${wallet_name}"
    local bin_dir="${BINARIES_DIR}/${PLATFORM}"
    local beam_wallet="${bin_dir}/beam-wallet"

    if [ -f "${wallet_dir}/wallet.db" ]; then
        success "Wallet '${wallet_name}' already exists"
        return
    fi

    mkdir -p "${wallet_dir}"
    echo ""
    echo -e "${BOLD}Creating BEAM wallet '${wallet_name}'${NC}"
    echo -e "${YELLOW}IMPORTANT: Save your seed phrase! It's the only way to recover your wallet.${NC}"
    echo ""

    read -sp "Enter wallet password: " WALLET_PASS
    echo ""
    read -sp "Confirm password: " WALLET_PASS2
    echo ""

    if [ "${WALLET_PASS}" != "${WALLET_PASS2}" ]; then
        error "Passwords don't match"
        exit 1
    fi

    if [ ${#WALLET_PASS} -lt 6 ]; then
        error "Password must be at least 6 characters"
        exit 1
    fi

    "${beam_wallet}" init \
        --wallet_path="${wallet_dir}/wallet.db" \
        --pass="${WALLET_PASS}" 2>&1

    if [ -f "${wallet_dir}/wallet.db" ]; then
        success "Wallet created at ${wallet_dir}/wallet.db"
        echo ""
        echo -e "${RED}${BOLD}⚠ SAVE YOUR SEED PHRASE SHOWN ABOVE ⚠${NC}"
        echo -e "${RED}Without it, your funds cannot be recovered.${NC}"
        echo ""

        # Save password hash for auto-start (optional)
        echo "${wallet_name}" > "${SCRIPT_DIR}/.active_wallet"
    else
        error "Failed to create wallet"
        exit 1
    fi
}

restore_wallet() {
    local wallet_name="${1:-beampay}"
    local wallet_dir="${WALLETS_DIR}/${wallet_name}"
    local bin_dir="${BINARIES_DIR}/${PLATFORM}"
    local beam_wallet="${bin_dir}/beam-wallet"

    mkdir -p "${wallet_dir}"

    echo -e "${BOLD}Restore BEAM wallet '${wallet_name}'${NC}"
    read -sp "Enter wallet password: " WALLET_PASS
    echo ""
    echo "Enter your 12-word seed phrase:"
    read -r SEED_PHRASE

    "${beam_wallet}" restore \
        --wallet_path="${wallet_dir}/wallet.db" \
        --pass="${WALLET_PASS}" \
        --seed_phrase="${SEED_PHRASE}" 2>&1

    if [ -f "${wallet_dir}/wallet.db" ]; then
        success "Wallet restored"
        echo "${wallet_name}" > "${SCRIPT_DIR}/.active_wallet"
    else
        error "Failed to restore wallet"
        exit 1
    fi
}

# ──────────────────────────────────────────────────────────────
# Start services
# ──────────────────────────────────────────────────────────────
start_mongodb() {
    if pgrep -x mongod &>/dev/null; then
        success "MongoDB already running"
        return
    fi

    if [ "${MONGO_VIA_DOCKER}" = "1" ]; then
        info "Starting MongoDB via Docker..."
        docker run -d --name beampay-mongo -p 127.0.0.1:27017:27017 \
            -v "${DATA_DIR}/mongo:/data/db" \
            mongo:7 &>/dev/null 2>&1 || {
            # Container might already exist
            docker start beampay-mongo &>/dev/null 2>&1 || true
        }
        success "MongoDB started (Docker)"
    else
        mkdir -p "${DATA_DIR}/mongo"
        info "Starting MongoDB..."
        mongod --dbpath "${DATA_DIR}/mongo" --fork --logpath "${LOGS_DIR}/mongod.log" &>/dev/null 2>&1 || {
            warn "MongoDB may already be running or needs sudo"
        }
        success "MongoDB started"
    fi
}

start_wallet_api() {
    local wallet_name
    if [ -f "${SCRIPT_DIR}/.active_wallet" ]; then
        wallet_name=$(cat "${SCRIPT_DIR}/.active_wallet")
    else
        wallet_name="beampay"
    fi

    local wallet_dir="${WALLETS_DIR}/${wallet_name}"
    local bin_dir="${BINARIES_DIR}/${PLATFORM}"

    if [ ! -f "${wallet_dir}/wallet.db" ]; then
        warn "No wallet found. Create one first with: $0 wallet-create"
        return 1
    fi

    # Check if already running
    if [ -f "${WALLET_API_PID}" ] && kill -0 "$(cat "${WALLET_API_PID}")" 2>/dev/null; then
        success "wallet-api already running (PID $(cat "${WALLET_API_PID}"))"
        return
    fi

    read -sp "Enter wallet password for '${wallet_name}': " WALLET_PASS
    echo ""

    mkdir -p "${LOGS_DIR}"
    local node_addr="eu-node01.mainnet.beam.mw:8100"

    info "Starting wallet-api..."
    "${bin_dir}/wallet-api" \
        --wallet_path="${wallet_dir}/wallet.db" \
        --pass="${WALLET_PASS}" \
        --node_addr="${node_addr}" \
        --port=10000 \
        --use_http=1 \
        --enable_assets \
        > "${LOGS_DIR}/wallet-api.log" 2>&1 &

    echo $! > "${WALLET_API_PID}"

    # Wait for wallet-api to be ready
    info "Waiting for wallet-api to start..."
    for i in $(seq 1 20); do
        if curl -s http://127.0.0.1:10000/api/wallet \
            -d '{"jsonrpc":"2.0","id":1,"method":"wallet_status"}' \
            -H "Content-Type: application/json" &>/dev/null; then
            success "wallet-api running on port 10000 (PID $(cat "${WALLET_API_PID}"))"
            return
        fi
        sleep 1
    done
    warn "wallet-api started but may still be syncing"
}

start_server() {
    # Check if already running
    if [ -f "${SERVER_PID}" ] && kill -0 "$(cat "${SERVER_PID}")" 2>/dev/null; then
        success "BeamPayServer already running (PID $(cat "${SERVER_PID}"))"
        return
    fi

    source "${SCRIPT_DIR}/.venv/bin/activate"
    mkdir -p "${LOGS_DIR}"

    info "Starting BeamPayServer..."
    cd "${SCRIPT_DIR}"
    python3 -m app.main > "${LOGS_DIR}/server.log" 2>&1 &
    echo $! > "${SERVER_PID}"

    sleep 2
    if kill -0 "$(cat "${SERVER_PID}")" 2>/dev/null; then
        success "BeamPayServer running on http://0.0.0.0:8420 (PID $(cat "${SERVER_PID}"))"
    else
        error "BeamPayServer failed to start. Check ${LOGS_DIR}/server.log"
        exit 1
    fi
}

# ──────────────────────────────────────────────────────────────
# Local node (optional - uses symlinked node.db from LightWallet)
# ──────────────────────────────────────────────────────────────
start_local_node() {
    local bin_dir="${BINARIES_DIR}/${PLATFORM}"
    local node_bin="${bin_dir}/beam-node"
    local node_data="${SCRIPT_DIR}/node_data"
    local lw_node_db="${LIGHTWALLET_DIR}/node_data/node.db"

    if [ ! -f "$node_bin" ]; then
        error "beam-node binary not found at ${node_bin}"
        return 1
    fi

    if [ -f "${NODE_PID_FILE}" ] && kill -0 "$(cat "${NODE_PID_FILE}")" 2>/dev/null; then
        success "beam-node already running (PID $(cat "${NODE_PID_FILE}"))"
        return
    fi

    mkdir -p "$node_data"

    # Symlink node.db from LightWallet if available
    if [ -f "$lw_node_db" ] && [ ! -f "${node_data}/node.db" ]; then
        ln -sf "$lw_node_db" "${node_data}/node.db"
        info "Symlinked node.db from LightWallet"
    fi
    local lw_utxo="${LIGHTWALLET_DIR}/node_data/node-utxo-image.bin"
    if [ -f "$lw_utxo" ] && [ ! -f "${node_data}/node-utxo-image.bin" ]; then
        ln -sf "$lw_utxo" "${node_data}/node-utxo-image.bin"
    fi

    if [ ! -f "${node_data}/node.db" ]; then
        warn "No node.db found - beam-node will sync from scratch (slow)"
    fi

    # Export owner key from active wallet
    local wallet_name
    if [ -f "${SCRIPT_DIR}/.active_wallet" ]; then
        wallet_name=$(cat "${SCRIPT_DIR}/.active_wallet")
    else
        wallet_name="beampay"
    fi
    local wallet_dir="${WALLETS_DIR}/${wallet_name}"
    local owner_key_arg=""
    if [ -f "${wallet_dir}/wallet.db" ]; then
        read -sp "Enter wallet password for owner key export: " WALLET_PASS
        echo ""
        local ok
        ok=$("${bin_dir}/beam-wallet" export_owner_key \
            --wallet_path="${wallet_dir}/wallet.db" \
            --pass="${WALLET_PASS}" 2>&1 | grep -oE '[A-Fa-f0-9]{64,}' | head -1)
        if [ -n "$ok" ]; then
            owner_key_arg="--owner_key=${ok}"
            success "Owner key exported"
        else
            warn "Could not export owner key"
        fi
    fi

    mkdir -p "${LOGS_DIR}"
    info "Starting beam-node on port 10005..."
    "${node_bin}" \
        --port=10005 \
        --storage="${node_data}/node.db" \
        --fast_sync=1 \
        --peer=eu-node01.mainnet.beam.mw:8100,eu-node02.mainnet.beam.mw:8100 \
        ${owner_key_arg} \
        > "${LOGS_DIR}/beam-node.log" 2>&1 &

    echo $! > "${NODE_PID_FILE}"
    sleep 3

    if kill -0 "$(cat "${NODE_PID_FILE}")" 2>/dev/null; then
        success "beam-node started (PID $(cat "${NODE_PID_FILE}"))"
    else
        error "beam-node failed to start. Check ${LOGS_DIR}/beam-node.log"
    fi
}

# ──────────────────────────────────────────────────────────────
# Stop services
# ──────────────────────────────────────────────────────────────
stop_all() {
    info "Stopping services..."

    if [ -f "${SERVER_PID}" ]; then
        kill "$(cat "${SERVER_PID}")" 2>/dev/null && success "BeamPayServer stopped" || true
        rm -f "${SERVER_PID}"
    fi

    if [ -f "${WALLET_API_PID}" ]; then
        kill "$(cat "${WALLET_API_PID}")" 2>/dev/null && success "wallet-api stopped" || true
        rm -f "${WALLET_API_PID}"
    fi

    if [ -f "${NODE_PID_FILE}" ]; then
        kill "$(cat "${NODE_PID_FILE}")" 2>/dev/null && success "beam-node stopped" || true
        rm -f "${NODE_PID_FILE}"
    fi

    if [ "${MONGO_VIA_DOCKER}" = "1" ]; then
        docker stop beampay-mongo 2>/dev/null || true
    fi
}

# ──────────────────────────────────────────────────────────────
# Status
# ──────────────────────────────────────────────────────────────
show_status() {
    echo ""
    echo -e "${BOLD}BeamPayServer Status${NC}"
    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"

    # MongoDB
    if pgrep -x mongod &>/dev/null || docker ps --format '{{.Names}}' 2>/dev/null | grep -q beampay-mongo; then
        echo -e "  MongoDB:        ${GREEN}running${NC}"
    else
        echo -e "  MongoDB:        ${RED}stopped${NC}"
    fi

    # wallet-api
    if [ -f "${WALLET_API_PID}" ] && kill -0 "$(cat "${WALLET_API_PID}")" 2>/dev/null; then
        echo -e "  wallet-api:     ${GREEN}running${NC} (PID $(cat "${WALLET_API_PID}"))"
    else
        echo -e "  wallet-api:     ${RED}stopped${NC}"
    fi

    # BeamPayServer
    if [ -f "${SERVER_PID}" ] && kill -0 "$(cat "${SERVER_PID}")" 2>/dev/null; then
        echo -e "  BeamPayServer:  ${GREEN}running${NC} (PID $(cat "${SERVER_PID}"))"
        echo -e "  URL:            ${CYAN}http://localhost:8420${NC}"
        echo -e "  API docs:       ${CYAN}http://localhost:8420/docs${NC}"
    else
        echo -e "  BeamPayServer:  ${RED}stopped${NC}"
    fi

    # Wallet
    if [ -f "${SCRIPT_DIR}/.active_wallet" ]; then
        local wname=$(cat "${SCRIPT_DIR}/.active_wallet")
        echo -e "  Active wallet:  ${CYAN}${wname}${NC}"
    else
        echo -e "  Active wallet:  ${YELLOW}none${NC}"
    fi

    # Wallet connection test
    if curl -s http://127.0.0.1:10000/api/wallet \
        -d '{"jsonrpc":"2.0","id":1,"method":"wallet_status"}' \
        -H "Content-Type: application/json" 2>/dev/null | grep -q '"result"'; then
        echo -e "  Wallet sync:    ${GREEN}connected${NC}"
    else
        echo -e "  Wallet sync:    ${YELLOW}not connected${NC}"
    fi

    echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo ""
}

# ──────────────────────────────────────────────────────────────
# Run tests
# ──────────────────────────────────────────────────────────────
run_tests() {
    source "${SCRIPT_DIR}/.venv/bin/activate"
    info "Running test suite..."
    python3 "${SCRIPT_DIR}/tests/test_api.py"
}

# ──────────────────────────────────────────────────────────────
# Full setup (one-click)
# ──────────────────────────────────────────────────────────────
full_setup() {
    echo ""
    echo -e "${BOLD}${CYAN}═══════════════════════════════════════${NC}"
    echo -e "${BOLD}  BeamPayServer - One-Click Setup${NC}"
    echo -e "${BOLD}${CYAN}═══════════════════════════════════════${NC}"
    echo ""

    detect_platform
    check_dependencies
    download_binaries
    setup_python
    setup_env
    start_mongodb

    # Wallet setup
    if [ ! -f "${WALLETS_DIR}/beampay/wallet.db" ]; then
        echo ""
        echo -e "${BOLD}Wallet Setup${NC}"
        echo "  1) Create new wallet"
        echo "  2) Restore from seed phrase"
        echo "  3) Skip (start without wallet)"
        echo ""
        read -p "Choice [1/2/3]: " choice
        case "${choice}" in
            1) create_wallet "beampay" ;;
            2) restore_wallet "beampay" ;;
            3) warn "Skipping wallet setup. Wallet-dependent features won't work." ;;
        esac
    fi

    # Start wallet-api (if wallet exists)
    if [ -f "${WALLETS_DIR}/beampay/wallet.db" ]; then
        start_wallet_api
    fi

    start_server

    echo ""
    echo -e "${BOLD}${GREEN}═══════════════════════════════════════${NC}"
    echo -e "${BOLD}${GREEN}  BeamPayServer is ready!${NC}"
    echo -e "${BOLD}${GREEN}═══════════════════════════════════════${NC}"
    echo ""
    echo -e "  Server:    ${CYAN}http://localhost:8420${NC}"
    echo -e "  API docs:  ${CYAN}http://localhost:8420/docs${NC}"
    echo -e "  Health:    ${CYAN}http://localhost:8420/api/v1/health${NC}"
    echo ""
    echo -e "  Stop:      ${YELLOW}./deploy.sh stop${NC}"
    echo -e "  Status:    ${YELLOW}./deploy.sh status${NC}"
    echo -e "  Tests:     ${YELLOW}./deploy.sh test${NC}"
    echo -e "  Logs:      ${YELLOW}tail -f logs/server.log${NC}"
    echo ""
}

# ──────────────────────────────────────────────────────────────
# Main
# ──────────────────────────────────────────────────────────────
mkdir -p "${LOGS_DIR}" "${DATA_DIR}"

case "${1}" in
    setup|install|"")
        full_setup
        ;;
    start)
        detect_platform
        start_mongodb
        start_wallet_api
        start_server
        show_status
        ;;
    stop)
        detect_platform
        stop_all
        ;;
    restart)
        detect_platform
        stop_all
        sleep 2
        start_mongodb
        start_wallet_api
        start_server
        show_status
        ;;
    status)
        detect_platform
        show_status
        ;;
    test)
        run_tests
        ;;
    deploy-test)
        shift
        bash "${SCRIPT_DIR}/tests/test_deployment.sh" "$@"
        ;;
    node-start)
        detect_platform
        start_local_node
        ;;
    wallet-create)
        detect_platform
        download_binaries
        create_wallet "${2:-beampay}"
        ;;
    wallet-restore)
        detect_platform
        download_binaries
        restore_wallet "${2:-beampay}"
        ;;
    wallet-start)
        detect_platform
        start_wallet_api
        ;;
    logs)
        tail -f "${LOGS_DIR}/server.log" "${LOGS_DIR}/wallet-api.log" 2>/dev/null
        ;;
    help)
        echo ""
        echo -e "${BOLD}BeamPayServer Deployment${NC}"
        echo ""
        echo "Usage: ./deploy.sh [command]"
        echo ""
        echo "Commands:"
        echo "  setup           Full one-click setup (default)"
        echo "  start           Start all services"
        echo "  stop            Stop all services"
        echo "  restart         Restart all services"
        echo "  status          Show service status"
        echo "  test            Run test suite"
        echo "  deploy-test     Run E2E deployment test (see tests/test_deployment.sh)"
        echo "  wallet-create   Create a new BEAM wallet"
        echo "  wallet-restore  Restore wallet from seed phrase"
        echo "  wallet-start    Start wallet-api only"
        echo "  node-start      Start local beam-node (uses LightWallet node.db)"
        echo "  logs            Tail all log files"
        echo "  help            Show this help"
        echo ""
        ;;
    *)
        error "Unknown command: $1"
        echo "Run './deploy.sh help' for usage"
        exit 1
        ;;
esac
