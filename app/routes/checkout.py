"""
Public checkout page - BTCPay Server compatible checkout UI.
Matches BTCPay's familiar layout: timer bar, payment method tabs,
QR code, copy buttons, details panel, status screens.
"""
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse
from app.db import db
from app.config import GROTH_PER_BEAM, HOST, PORT
import html as html_mod

router = APIRouter(tags=["Checkout"])


def esc(s):
    """Escape HTML to prevent XSS."""
    return html_mod.escape(str(s)) if s else ""


@router.get("/i/{invoice_id}", response_class=HTMLResponse)
async def checkout_page(invoice_id: str, request: Request):
    inv = await db.invoices.find_one({"_id": invoice_id})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")

    store = await db.stores.find_one({"_id": inv["storeId"]})
    store_name = esc(store["name"]) if store else "Store"
    custom_logo = esc(store.get("customLogo", "")) if store else ""

    status = inv["status"]
    address = esc(inv.get("checkoutAddress", ""))
    amount = inv["amount"]
    currency = esc(inv.get("currency", "BEAM"))
    item_desc = esc(inv.get("itemDesc", ""))
    order_id = esc(inv.get("orderId", ""))
    amount_paid = float(inv.get("amountPaid", "0"))
    amount_due = amount - amount_paid
    is_paid_full = amount_due <= 0 and amount_paid > 0
    display_amount_label = "Paid in Full" if is_paid_full else "Amount Due"
    display_amount_value = f"{amount:.8g}" if is_paid_full else f"{amount_due:.8g}"
    display_amount_class = "amount-value success-color" if is_paid_full else "amount-value"
    expiration = inv.get("expirationTime", "")
    redirect_url = esc(inv.get("checkout", {}).get("redirectUrl", ""))
    invoice_id_esc = esc(invoice_id)

    base_url = f"http://{HOST}:{PORT}"

    # Payment list HTML
    payments = inv.get("payments", [])
    payments_html = ""
    if payments:
        items = ""
        for p in payments:
            p_status = "confirmed" if "Complete" in str(p.get("status", "")) else "pending"
            items += f"""<div class="payment-row">
                <span class="payment-amount">+{p.get('value', 0):.8g} {currency}</span>
                <span class="payment-badge {p_status}">{p.get('status', 'Pending')}</span>
            </div>"""
        payments_html = f"""<div class="payment-list">
            <div class="section-label">Payments Received</div>
            {items}
        </div>"""

    # Build status-specific content
    if status == "Settled":
        main_content = f"""
        <div class="result-section">
            <div class="result-icon success-bg">
                <svg viewBox="0 0 24 24" fill="none"><path d="M20 6L9 17l-5-5" stroke="white" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/></svg>
            </div>
            <h2 class="result-title success-color">Payment Complete</h2>
            <p class="result-desc">This invoice has been paid in full.</p>
            <div class="info-grid">
                <div class="info-row"><span class="info-label">Total Paid</span><span class="info-value mono success-color">{amount_paid:.8g} {currency}</span></div>
                <div class="info-row"><span class="info-label">Invoice Amount</span><span class="info-value mono">{amount:.8g} {currency}</span></div>
                {f'<div class="info-row"><span class="info-label">Order</span><span class="info-value">{order_id}</span></div>' if order_id else ''}
            </div>
            {payments_html}
            {f'<p class="redirect-note">Redirecting to store...</p>' if redirect_url else ''}
        </div>"""
    elif status in ("Expired", "Invalid"):
        label = "Expired" if status == "Expired" else "Invalid"
        main_content = f"""
        <div class="result-section">
            <div class="result-icon error-bg">
                <svg viewBox="0 0 24 24" fill="none"><path d="M18 6L6 18M6 6l12 12" stroke="white" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/></svg>
            </div>
            <h2 class="result-title error-color">Invoice {label}</h2>
            <p class="result-desc">{"This invoice has expired. Please create a new payment." if status == "Expired" else "This invoice has been marked as invalid."}</p>
            <div class="info-grid">
                <div class="info-row"><span class="info-label">Requested</span><span class="info-value mono">{amount:.8g} {currency}</span></div>
                <div class="info-row"><span class="info-label">Received</span><span class="info-value mono error-color">{amount_paid:.8g} {currency}</span></div>
            </div>
            {payments_html}
        </div>"""
    else:
        # New or Processing - show payment interface
        processing_banner = ""
        if status == "Processing":
            processing_banner = """<div class="processing-banner">
                <div class="spinner"></div>
                <span>Payment detected &mdash; waiting for confirmations...</span>
            </div>"""

        main_content = f"""
        <!-- Timer bar (BTCPay style - at top) -->
        {"<div class='timer-section'><div class='timer-bar-fill' id='timer-fill'></div><div class='timer-text' id='timer'>--:-- remaining</div></div>" if status == "New" else ""}

        {processing_banner}

        <!-- Payment method tab (BTCPay style) -->
        <div class="payment-method-tabs">
            <div class="method-tab active">
                <img src="https://buybeam.my/beam-logo.svg" alt="BEAM" width="20" height="20" style="border-radius:50%">
                BEAM
            </div>
        </div>

        <!-- Amount due (BTCPay style - large centered) -->
        <div class="amount-section">
            <div class="amount-label">{display_amount_label}</div>
            <div class="amount-row">
                <span class="{display_amount_class}">{display_amount_value}</span>
                <span class="amount-currency">{currency}</span>
                <button class="copy-small" onclick="copyText('{display_amount_value}')" title="Copy amount">
                    <svg width="14" height="14" viewBox="0 0 16 16" fill="none"><rect x="2" y="6" width="8" height="8" rx="1" stroke="currentColor" stroke-width="1.5"/><path d="M6 6V4a2 2 0 012-2h4a2 2 0 012 2v4a2 2 0 01-2 2h-2" stroke="currentColor" stroke-width="1.5"/></svg>
                </button>
            </div>
        </div>

        <!-- QR Code (BTCPay style) -->
        <div class="qr-section">
            <div id="qr-area"></div>
        </div>

        <!-- Address (BTCPay style - copy section) -->
        <div class="address-section">
            <div class="address-label-row">
                <span class="section-label">Destination Address</span>
            </div>
            <div class="address-box">
                <code class="address-text" id="address-text">{address}</code>
                <button class="copy-btn" id="copy-btn" onclick="copyAddress('{address}')">
                    <svg width="16" height="16" viewBox="0 0 16 16" fill="none"><rect x="2" y="6" width="8" height="8" rx="1" stroke="currentColor" stroke-width="1.5"/><path d="M6 6V4a2 2 0 012-2h4a2 2 0 012 2v4a2 2 0 01-2 2h-2" stroke="currentColor" stroke-width="1.5"/></svg>
                    Copy
                </button>
            </div>
        </div>

        <!-- Details panel (BTCPay style - collapsible) -->
        <button class="details-toggle" onclick="toggleDetails()">
            <span>Payment Details</span>
            <svg class="chevron" id="chevron" width="16" height="16" viewBox="0 0 16 16" fill="none"><path d="M4 6l4 4 4-4" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>
        </button>
        <div class="details-panel" id="details-panel">
            <div class="info-grid">
                <div class="info-row"><span class="info-label">Total Price</span><span class="info-value mono">{amount:.8g} {currency}</span></div>
                <div class="info-row"><span class="info-label">Amount Due</span><span class="info-value mono warning-color">{max(0, amount_due):.8g} {currency}</span></div>
                <div class="info-row"><span class="info-label">Amount Paid</span><span class="info-value mono{' success-color' if amount_paid > 0 else ''}">{amount_paid:.8g} {currency}</span></div>
                <div class="info-row"><span class="info-label">Network Fee</span><span class="info-value mono">0.001 BEAM</span></div>
                {f'<div class="info-row"><span class="info-label">Order ID</span><span class="info-value">{order_id}</span></div>' if order_id else ''}
                {f'<div class="info-row"><span class="info-label">Description</span><span class="info-value">{item_desc}</span></div>' if item_desc else ''}
            </div>
        </div>

        {payments_html}
        """

    # Custom logo HTML
    logo_img = f"<img src='{custom_logo}' alt='' class='store-logo'>" if custom_logo else ""

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Pay Invoice - {store_name}</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">
<script src="https://cdn.jsdelivr.net/npm/qrcode-generator@1.4.4/qrcode.min.js"></script>
<style>
:root {{
    --bg-body: #1e1e2f;
    --bg-card: #2a2a3d;
    --bg-input: #1a1a2e;
    --bg-tab: #353550;
    --bg-tab-active: #25c2a0;
    --text-primary: #f0f0f5;
    --text-secondary: #a0a0b8;
    --text-muted: #6b6b80;
    --accent: #25c2a0;
    --accent-hover: #1ea888;
    --success: #10b981;
    --warning: #f59e0b;
    --error: #ef4444;
    --border: #3a3a50;
    --radius: 8px;
    --radius-lg: 12px;
    --shadow: 0 8px 32px rgba(0,0,0,0.4);
}}
*, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}
body {{
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif;
    background: var(--bg-body);
    color: var(--text-primary);
    min-height: 100vh;
    display: flex;
    flex-direction: column;
    align-items: center;
    padding: 24px 16px;
}}
.mono {{ font-family: 'JetBrains Mono', monospace; }}
.success-color {{ color: var(--success) !important; }}
.warning-color {{ color: var(--warning) !important; }}
.error-color {{ color: var(--error) !important; }}

/* === Checkout Container (BTCPay style card) === */
.checkout-container {{
    width: 100%;
    max-width: 420px;
    background: var(--bg-card);
    border-radius: var(--radius-lg);
    box-shadow: var(--shadow);
    overflow: hidden;
    animation: fadeUp 0.3s ease;
}}
@keyframes fadeUp {{ from {{ opacity: 0; transform: translateY(12px); }} to {{ opacity: 1; transform: translateY(0); }} }}

/* === Store header (BTCPay style) === */
.store-header {{
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 8px;
    padding: 16px 20px;
    background: var(--bg-input);
    border-bottom: 1px solid var(--border);
    font-size: 0.875rem;
    color: var(--text-secondary);
}}
.store-logo {{ height: 24px; border-radius: 4px; }}
.store-name {{ font-weight: 600; color: var(--text-primary); }}

/* === Timer section (BTCPay style - progress bar at top) === */
.timer-section {{
    position: relative;
    height: 36px;
    background: var(--bg-input);
    border-bottom: 1px solid var(--border);
    overflow: hidden;
}}
.timer-bar-fill {{
    position: absolute;
    top: 0; left: 0; bottom: 0;
    background: linear-gradient(90deg, var(--accent), rgba(37, 194, 160, 0.3));
    width: 100%;
    transition: width 1s linear;
}}
.timer-text {{
    position: relative;
    z-index: 1;
    display: flex;
    align-items: center;
    justify-content: center;
    height: 100%;
    font-size: 0.8125rem;
    font-weight: 600;
    font-family: 'JetBrains Mono', monospace;
    color: var(--text-primary);
}}

/* === Processing banner === */
.processing-banner {{
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 10px;
    padding: 12px 20px;
    background: rgba(245, 158, 11, 0.1);
    border-bottom: 1px solid rgba(245, 158, 11, 0.2);
    font-size: 0.8125rem;
    color: var(--warning);
    font-weight: 500;
}}
.spinner {{
    width: 16px; height: 16px;
    border: 2px solid rgba(245, 158, 11, 0.3);
    border-top-color: var(--warning);
    border-radius: 50%;
    animation: spin 1s linear infinite;
}}
@keyframes spin {{ to {{ transform: rotate(360deg); }} }}

/* === Payment method tabs (BTCPay style) === */
.payment-method-tabs {{
    display: flex;
    padding: 12px 20px 0;
    gap: 8px;
}}
.method-tab {{
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 8px 16px;
    background: var(--bg-tab-active);
    color: #fff;
    border-radius: var(--radius) var(--radius) 0 0;
    font-size: 0.8125rem;
    font-weight: 600;
    cursor: default;
}}

/* === Amount section (BTCPay style) === */
.amount-section {{
    padding: 20px 20px 16px;
    text-align: center;
    border-bottom: 1px solid var(--border);
}}
.amount-label {{
    font-size: 0.75rem;
    color: var(--text-muted);
    text-transform: uppercase;
    letter-spacing: 0.06em;
    margin-bottom: 8px;
}}
.amount-row {{
    display: flex;
    align-items: baseline;
    justify-content: center;
    gap: 8px;
}}
.amount-value {{
    font-family: 'JetBrains Mono', monospace;
    font-size: 2rem;
    font-weight: 700;
    color: var(--text-primary);
}}
.amount-currency {{
    font-size: 1rem;
    font-weight: 600;
    color: var(--text-secondary);
}}
.copy-small {{
    background: none;
    border: 1px solid var(--border);
    border-radius: 4px;
    color: var(--text-muted);
    padding: 4px;
    cursor: pointer;
    display: flex;
    align-items: center;
    transition: all 0.15s;
}}
.copy-small:hover {{ color: var(--accent); border-color: var(--accent); }}

/* === QR section === */
.qr-section {{
    display: flex;
    justify-content: center;
    padding: 20px;
}}
#qr-area {{
    background: #fff;
    border-radius: var(--radius);
    padding: 8px;
    display: inline-block;
    line-height: 0;
}}
#qr-area img {{ display: block; }}

/* === Address section (BTCPay style) === */
.address-section {{
    padding: 0 20px 16px;
}}
.address-label-row {{
    margin-bottom: 8px;
}}
.section-label {{
    font-size: 0.6875rem;
    color: var(--text-muted);
    text-transform: uppercase;
    letter-spacing: 0.05em;
    font-weight: 600;
}}
.address-box {{
    display: flex;
    align-items: center;
    gap: 8px;
    background: var(--bg-input);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    padding: 10px 12px;
}}
.address-text {{
    flex: 1;
    font-family: 'JetBrains Mono', monospace;
    font-size: 0.6875rem;
    word-break: break-all;
    color: var(--text-primary);
    line-height: 1.6;
}}
.copy-btn {{
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 6px 12px;
    background: var(--accent);
    color: #fff;
    border: none;
    border-radius: var(--radius);
    font-size: 0.75rem;
    font-weight: 600;
    cursor: pointer;
    white-space: nowrap;
    font-family: 'Inter', sans-serif;
    transition: all 0.15s;
    flex-shrink: 0;
}}
.copy-btn:hover {{ background: var(--accent-hover); }}
.copy-btn.copied {{ background: var(--success); }}

/* === Details toggle (BTCPay style) === */
.details-toggle {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    width: 100%;
    padding: 12px 20px;
    background: none;
    border: none;
    border-top: 1px solid var(--border);
    color: var(--text-secondary);
    font-size: 0.8125rem;
    font-weight: 500;
    cursor: pointer;
    font-family: 'Inter', sans-serif;
    transition: color 0.15s;
}}
.details-toggle:hover {{ color: var(--text-primary); }}
.chevron {{ transition: transform 0.2s; }}
.chevron.open {{ transform: rotate(180deg); }}
.details-panel {{
    display: none;
    padding: 0 20px 16px;
}}
.details-panel.open {{ display: block; }}

/* === Info grid === */
.info-grid {{
    display: flex;
    flex-direction: column;
    gap: 0;
}}
.info-row {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 8px 0;
    border-bottom: 1px solid rgba(255,255,255,0.04);
}}
.info-row:last-child {{ border-bottom: none; }}
.info-label {{
    font-size: 0.8125rem;
    color: var(--text-secondary);
}}
.info-value {{
    font-size: 0.8125rem;
    font-weight: 500;
    text-align: right;
}}

/* === Payment list === */
.payment-list {{
    padding: 12px 20px 16px;
    border-top: 1px solid var(--border);
}}
.payment-row {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 8px 12px;
    background: var(--bg-input);
    border-radius: var(--radius);
    margin-top: 6px;
    font-size: 0.8125rem;
}}
.payment-amount {{ font-family: 'JetBrains Mono', monospace; color: var(--success); font-weight: 500; }}
.payment-badge {{
    font-size: 0.6875rem;
    padding: 2px 8px;
    border-radius: 4px;
    font-weight: 600;
}}
.payment-badge.confirmed {{ background: rgba(16,185,129,0.15); color: var(--success); }}
.payment-badge.pending {{ background: rgba(245,158,11,0.15); color: var(--warning); }}

/* === Result screens (settled/expired) === */
.result-section {{
    padding: 32px 20px;
    text-align: center;
}}
.result-icon {{
    width: 64px; height: 64px;
    border-radius: 50%;
    display: flex;
    align-items: center;
    justify-content: center;
    margin: 0 auto 16px;
    animation: scaleIn 0.35s ease;
}}
@keyframes scaleIn {{ from {{ transform: scale(0); }} to {{ transform: scale(1); }} }}
.result-icon svg {{ width: 32px; height: 32px; }}
.success-bg {{ background: linear-gradient(135deg, var(--accent), var(--success)); }}
.error-bg {{ background: linear-gradient(135deg, #ef4444, #dc2626); }}
.result-title {{
    font-size: 1.25rem;
    font-weight: 700;
    margin-bottom: 8px;
}}
.result-desc {{
    font-size: 0.875rem;
    color: var(--text-secondary);
    margin-bottom: 20px;
}}
.redirect-note {{
    margin-top: 16px;
    font-size: 0.8125rem;
    color: var(--text-muted);
    font-style: italic;
}}

/* === Footer === */
.checkout-footer {{
    padding: 16px 20px;
    text-align: center;
    font-size: 0.6875rem;
    color: var(--text-muted);
    border-top: 1px solid var(--border);
}}
.checkout-footer a {{ color: var(--accent); text-decoration: none; }}
.checkout-footer a:hover {{ color: var(--accent-hover); }}
.footer-brand {{
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 4px;
    margin-top: 16px;
    font-size: 0.6875rem;
    color: var(--text-muted);
}}

/* === Toast === */
.toast {{
    position: fixed;
    top: 20px;
    left: 50%;
    transform: translateX(-50%) translateY(-60px);
    padding: 10px 20px;
    background: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    color: var(--text-primary);
    font-size: 0.8125rem;
    box-shadow: var(--shadow);
    z-index: 1000;
    transition: transform 0.3s ease;
    display: flex;
    align-items: center;
    gap: 8px;
}}
.toast.show {{ transform: translateX(-50%) translateY(0); }}

/* === Responsive === */
@media (max-width: 480px) {{
    body {{ padding: 0; }}
    .checkout-container {{ border-radius: 0; min-height: 100vh; }}
    .amount-value {{ font-size: 1.5rem; }}
}}
</style>
</head>
<body>

<div class="checkout-container">
    <!-- Store header -->
    <div class="store-header">
        {logo_img}
        <span class="store-name">{store_name}</span>
    </div>

    {main_content}

    <!-- Footer -->
    <div class="checkout-footer">
        <a href="#">BeamPayServer</a> &middot; BEAM Privacy Blockchain
    </div>
</div>

<div class="footer-brand">
    <img src="https://buybeam.my/beam-logo.svg" alt="BEAM" width="14" height="14" style="border-radius:50%">
    Powered by BeamPayServer
</div>

<!-- Toast -->
<div class="toast" id="toast">
    <svg width="14" height="14" viewBox="0 0 16 16" fill="none"><path d="M13.3 4.3l-7 7L3 8" stroke="var(--success)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>
    <span id="toast-text">Copied!</span>
</div>

<script>
function copyAddress(text) {{
    navigator.clipboard.writeText(text).then(function() {{
        var btn = document.getElementById('copy-btn');
        btn.classList.add('copied');
        btn.innerHTML = '<svg width="16" height="16" viewBox="0 0 16 16" fill="none"><path d="M13.3 4.3l-7 7L3 8" stroke="white" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg> Copied!';
        showToast('Address copied to clipboard');
        setTimeout(function() {{
            btn.classList.remove('copied');
            btn.innerHTML = '<svg width="16" height="16" viewBox="0 0 16 16" fill="none"><rect x="2" y="6" width="8" height="8" rx="1" stroke="currentColor" stroke-width="1.5"/><path d="M6 6V4a2 2 0 012-2h4a2 2 0 012 2v4a2 2 0 01-2 2h-2" stroke="currentColor" stroke-width="1.5"/></svg> Copy';
        }}, 2500);
    }});
}}

function copyText(text) {{
    navigator.clipboard.writeText(text).then(function() {{
        showToast('Copied: ' + text);
    }});
}}

function showToast(msg) {{
    var t = document.getElementById('toast');
    document.getElementById('toast-text').textContent = msg;
    t.classList.add('show');
    setTimeout(function() {{ t.classList.remove('show'); }}, 2500);
}}

function toggleDetails() {{
    var panel = document.getElementById('details-panel');
    var chevron = document.getElementById('chevron');
    if (panel) {{
        panel.classList.toggle('open');
        chevron.classList.toggle('open');
    }}
}}

// Generate QR code for address
(function() {{
    var qrArea = document.getElementById('qr-area');
    var addr = '{address}';
    if (qrArea && addr && typeof qrcode !== 'undefined') {{
        var qr = qrcode(0, 'M');
        qr.addData(addr);
        qr.make();
        qrArea.innerHTML = qr.createImgTag(4, 8);
    }}
}})();

// AJAX status polling (BTCPay style - no full page reload)
var currentStatus = '{status}';
function pollStatus() {{
    fetch('{base_url}/i/{invoice_id_esc}/status')
        .then(function(r) {{ return r.json(); }})
        .then(function(data) {{
            if (data.status !== currentStatus) {{
                window.location.reload();
            }}
        }})
        .catch(function() {{}});
}}

{"" if status in ("Settled", "Invalid") else "setInterval(pollStatus, 10000);"}

// Timer countdown with progress bar (BTCPay style)
var timerEl = document.getElementById('timer');
var timerFill = document.getElementById('timer-fill');
if (timerEl) {{
    var exp = new Date("{expiration}").getTime();
    var created = new Date("{inv.get('createdTime', '')}").getTime();
    var totalDuration = exp - created;
    function updateTimer() {{
        var now = Date.now();
        var remaining = exp - now;
        if (remaining <= 0) {{
            timerEl.textContent = 'Expired';
            if (timerFill) timerFill.style.width = '0%';
            setTimeout(function() {{ window.location.reload(); }}, 2000);
            return;
        }}
        var m = Math.floor(remaining / 60000);
        var s = Math.floor((remaining % 60000) / 1000);
        timerEl.textContent = String(m).padStart(2, '0') + ':' + String(s).padStart(2, '0') + ' remaining';
        if (timerFill && totalDuration > 0) {{
            timerFill.style.width = Math.max(0, (remaining / totalDuration) * 100) + '%';
        }}
    }}
    updateTimer();
    setInterval(updateTimer, 1000);
}}

// Settled auto-redirect
{f'setTimeout(function(){{ window.location="{redirect_url}"; }}, 4000);' if status == "Settled" and redirect_url else ''}
</script>

</body>
</html>"""
    return HTMLResponse(content=html)


@router.get("/i/{invoice_id}/status")
async def checkout_status(invoice_id: str):
    """Public JSON status endpoint for AJAX polling."""
    inv = await db.invoices.find_one({"_id": invoice_id})
    if not inv:
        raise HTTPException(status_code=404, detail="Invoice not found")
    return {
        "status": inv["status"],
        "amountPaid": inv.get("amountPaid", "0"),
        "amountDue": str(inv["amount"] - float(inv.get("amountPaid", "0"))),
        "payments": inv.get("payments", []),
    }
