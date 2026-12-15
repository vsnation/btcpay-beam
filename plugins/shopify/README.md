# BeamPayServer for Shopify

## Integration Guide

Since BeamPayServer implements the BTCPay Greenfield API, you can use the existing
BTCPay Shopify integration with minimal changes.

### Setup

1. In your Shopify admin, go to **Settings > Payments > Manual payment methods**
2. Add a custom payment method named "BEAM Privacy"
3. Install the BeamPayServer Shopify app (or use the BTCPay Shopify app pointing to your BeamPayServer URL)

### API Flow

The Shopify integration uses these BeamPayServer endpoints:

```
POST /api/v1/stores/{storeId}/invoices    → Create invoice when order placed
GET  /i/{invoiceId}                        → Redirect customer to checkout
POST /api/v1/stores/{storeId}/webhooks     → Register webhook for order updates
```

The shop's API key only needs `btcpay.store.cancreateinvoice` (add `:{storeId}` to limit it to one store).
Register the webhook once, signed in as the store owner (`Authorization: Bearer <login token>`):
API keys can create and view invoices, nothing else.

### Webhook Events

Configure your webhook to listen for:
- `InvoiceSettled` → Mark order as paid
- `InvoiceExpired` → Cancel order
- `InvoiceInvalid` → Flag order for review

### Quick Integration Script

```javascript
// Shopify ScriptTag or Theme App Extension
const BEAMPAY_URL = 'https://your-beampayserver.com';
const API_KEY = 'bps_your_api_key';
const STORE_ID = 'your_store_id';

async function createBeamInvoice(orderId, amount) {
    const response = await fetch(`${BEAMPAY_URL}/api/v1/stores/${STORE_ID}/invoices`, {
        method: 'POST',
        headers: {
            'Authorization': `token ${API_KEY}`,
            'Content-Type': 'application/json',
        },
        body: JSON.stringify({
            amount: amount,
            currency: 'BEAM',
            orderId: String(orderId),
            checkout: {
                redirectUrl: `${window.location.origin}/thank-you`,
            },
        }),
    });
    const invoice = await response.json();
    window.location.href = invoice.checkoutLink;
}
```
