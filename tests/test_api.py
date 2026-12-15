"""
Comprehensive test suite for BeamPayServer.
Tests all BTCPay Greenfield-compatible endpoints.
"""
import asyncio
import sys
import os
import json
import time
import httpx

BASE_URL = os.getenv("BEAMPAY_TEST_URL", "http://127.0.0.1:8420")

# Test state
state = {
    "token": None,
    "api_key": None,
    "user_id": None,
    "store_id": None,
    "invoice_id": None,
    "webhook_id": None,
    "pr_id": None,
    "pp_id": None,
    "payout_id": None,
}

passed = 0
failed = 0
skipped = 0
errors = []
wallet_available = False


def headers(api_key=None, bearer=None, anonymous=False):
    h = {"Content-Type": "application/json"}
    if anonymous:
        return h
    if bearer is not None:
        h["Authorization"] = f"Bearer {bearer}"
    elif api_key is not None:
        h["Authorization"] = f"token {api_key}"
    elif state["token"]:
        h["Authorization"] = f"Bearer {state['token']}"
    elif state["api_key"]:
        h["Authorization"] = f"token {state['api_key']}"
    return h


async def test(name, method, path, expected_status=200, body=None, check=None, needs_wallet=False, api_key=None,
               bearer=None, anonymous=False):
    global passed, failed, skipped
    url = f"{BASE_URL}{path}"

    if needs_wallet and not wallet_available:
        skipped += 1
        print(f"  [SKIP] {name} (wallet not available)")
        return None

    try:
        async with httpx.AsyncClient(timeout=30) as client:
            if method == "GET":
                r = await client.get(url, headers=headers(api_key, bearer, anonymous))
            elif method == "POST":
                r = await client.post(url, headers=headers(api_key, bearer, anonymous), json=body)
            elif method == "PUT":
                r = await client.put(url, headers=headers(api_key, bearer, anonymous), json=body)
            elif method == "DELETE":
                r = await client.delete(url, headers=headers(api_key, bearer, anonymous))
            else:
                raise ValueError(f"Unknown method: {method}")

        if r.status_code != expected_status:
            failed += 1
            msg = f"FAIL {name}: expected {expected_status}, got {r.status_code} - {r.text[:200]}"
            errors.append(msg)
            print(f"  [FAIL] {name} (status {r.status_code})")
            return None

        content_type = r.headers.get("content-type", "")
        if "application/json" in content_type:
            data = r.json() if r.text else {}
        else:
            data = {"_raw": r.text}
        if check:
            check(data)
        passed += 1
        print(f"  [OK]   {name}")
        return data

    except Exception as e:
        failed += 1
        msg = f"ERROR {name}: {e}"
        errors.append(msg)
        print(f"  [ERR]  {name}: {e}")
        return None


async def run_tests():
    global passed, failed

    print("=" * 60)
    print("BeamPayServer Test Suite")
    print("=" * 60)

    # ── Health ──
    print("\n--- Health & Server Info ---")
    await test("Health check", "GET", "/api/v1/health")
    await test("Server info", "GET", "/api/v1/server/info")
    await test("Root endpoint", "GET", "/")

    # ── Users ──
    print("\n--- Users ---")
    email = f"test_{int(time.time())}@beam.test"
    data = await test("Create user", "POST", "/api/v1/users", body={
        "email": email,
        "password": "testpass123",
    })
    if data:
        state["token"] = data.get("token")
        state["user_id"] = data.get("id")

    data = await test("Login", "POST", "/api/v1/api-keys/authorize", body={
        "email": email,
        "password": "testpass123",
    })
    if data:
        state["token"] = data.get("token")

    await test("Get current user", "GET", "/api/v1/users/me")

    # ── API Keys ──
    print("\n--- API Keys ---")
    data = await test("Create API key", "POST", "/api/v1/api-keys", body={
        "label": "test-key",
        "permissions": ["btcpay.store.canviewinvoices", "btcpay.store.cancreateinvoice"],
    })
    if data:
        state["api_key"] = data.get("apiKey")

    await test("Get current key", "GET", "/api/v1/api-keys/current")

    # ── Stores ──
    print("\n--- Stores ---")
    data = await test("Create store", "POST", "/api/v1/stores", body={
        "name": "Test Store",
        "defaultPaymentMethod": "BEAM",
        "speedPolicy": "MediumSpeed",
    })
    if data:
        state["store_id"] = data.get("id")

    sid = state["store_id"]
    await test("Get store", "GET", f"/api/v1/stores/{sid}")
    await test("List stores", "GET", "/api/v1/stores")
    await test("Update store", "PUT", f"/api/v1/stores/{sid}", body={
        "name": "Updated Test Store",
        "speedPolicy": "HighSpeed",
    })

    # ── Check wallet availability ──
    global wallet_available
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            r = await client.get(f"{BASE_URL}/api/v1/server/info", headers=headers())
            info = r.json()
            wallet_available = info.get("walletConnected", False)
    except Exception:
        wallet_available = False
    print(f"\n  Wallet available: {wallet_available}")

    # ── Invoices ──
    print("\n--- Invoices ---")
    data = await test("Create invoice", "POST", f"/api/v1/stores/{sid}/invoices", body={
        "amount": 1.5,
        "currency": "BEAM",
        "orderId": "ORDER-001",
        "itemDesc": "Test Product",
        "metadata": {"test": True},
        "checkout": {
            "expirationMinutes": 30,
            "speedPolicy": "MediumSpeed",
            "redirectUrl": "https://example.com/thanks",
        },
    }, needs_wallet=True)
    if data:
        state["invoice_id"] = data.get("id")

    iid = state["invoice_id"]
    await test("Get invoice", "GET", f"/api/v1/stores/{sid}/invoices/{iid}", needs_wallet=True)
    await test("List invoices", "GET", f"/api/v1/stores/{sid}/invoices")
    await test("List invoices by orderId", "GET", f"/api/v1/stores/{sid}/invoices?orderId=ORDER-001")
    await test("Get payment methods", "GET", f"/api/v1/stores/{sid}/invoices/{iid}/payment-methods", needs_wallet=True)
    await test("Update invoice metadata", "PUT", f"/api/v1/stores/{sid}/invoices/{iid}", body={
        "test": True, "updated": True,
    }, needs_wallet=True)

    # ── API Key Permissions ──
    print("\n--- API Key Permissions ---")
    keys = "/api/v1/api-keys"
    invoices = f"/api/v1/stores/{sid}/invoices"
    wallet = f"/api/v1/stores/{sid}/payment-methods/BEAM/wallet"

    if state["api_key"]:
        key = state["api_key"]
        await test("List invoices with default key", "GET", invoices, api_key=key)
        await test("Deny access outside owned stores", "GET", "/api/v1/stores/other/invoices",
                   expected_status=403, api_key=key)
        for name, method, path in [
            ("wallet transfers", "POST", wallet + "/send"),
            ("wallet history", "GET", wallet + "/transactions"),
            ("key creation", "POST", keys),
            ("webhook access", "GET", f"/api/v1/stores/{sid}/webhooks"),
            ("manual settlement", "POST", f"{invoices}/{iid}/status"),
        ]:
            await test(f"Deny {name}", method, path, expected_status=403, api_key=key)

    reader = await test("Create invoice read key", "POST", keys, body={
        "label": "reader",
        "permissions": [f"btcpay.store.canviewinvoices:{sid}"],
    })
    if reader:
        def check_reader(data):
            assert data["permissions"] == reader["permissions"]

        key = reader["apiKey"]
        await test("Check active key permissions", "GET", keys + "/current", api_key=key, check=check_reader)
        await test("List invoices with read key", "GET", invoices, api_key=key)
        await test("Get invoice with read key", "GET", f"{invoices}/{iid}", api_key=key, needs_wallet=True)
        await test("Get payment methods with read key", "GET", f"{invoices}/{iid}/payment-methods",
                   api_key=key, needs_wallet=True)
        await test("Deny creation with read key", "POST", invoices, body={"amount": 1},
                   expected_status=403, api_key=key)
        other = await test("Create second store", "POST", "/api/v1/stores", body={"name": "Second Store"})
        if other:
            await test("Deny access to second store", "GET", f"/api/v1/stores/{other['id']}/invoices",
                       expected_status=403, api_key=key)

    writer = await test("Create invoice creation key", "POST", keys, body={
        "permissions": ["btcpay.store.cancreateinvoice"],
    })
    if writer:
        key = writer["apiKey"]
        await test("Create invoice with create key", "POST", invoices, body={"amount": 1, "currency": "BEAM"},
                   api_key=key, needs_wallet=True)
        await test("Deny listing with create key", "GET", invoices, expected_status=403, api_key=key)

    # Checkout page
    await test("Checkout page (HTML)", "GET", f"/i/{iid}", needs_wallet=True)
    await test("Checkout status (JSON)", "GET", f"/i/{iid}/status", needs_wallet=True)

    # ── Webhooks ──
    print("\n--- Webhooks ---")
    data = await test("Create webhook", "POST", f"/api/v1/stores/{sid}/webhooks", body={
        "url": "https://httpbin.org/post",
        "events": ["InvoiceSettled", "InvoiceExpired"],
        "secret": "test-secret-123",
        "enabled": True,
    })
    if data:
        state["webhook_id"] = data.get("id")

    wid = state["webhook_id"]
    await test("Get webhook", "GET", f"/api/v1/stores/{sid}/webhooks/{wid}")
    await test("List webhooks", "GET", f"/api/v1/stores/{sid}/webhooks")
    await test("Update webhook", "PUT", f"/api/v1/stores/{sid}/webhooks/{wid}", body={
        "url": "https://httpbin.org/post",
        "enabled": True,
    })
    await test("List webhook deliveries", "GET", f"/api/v1/stores/{sid}/webhooks/{wid}/deliveries")

    # ── Payment Requests ──
    print("\n--- Payment Requests ---")
    data = await test("Create payment request", "POST", f"/api/v1/stores/{sid}/payment-requests", body={
        "title": "Donation",
        "amount": 10.0,
        "currency": "BEAM",
        "description": "Support our project",
    })
    if data:
        state["pr_id"] = data.get("id")

    prid = state["pr_id"]
    await test("Get payment request", "GET", f"/api/v1/stores/{sid}/payment-requests/{prid}")
    await test("List payment requests", "GET", f"/api/v1/stores/{sid}/payment-requests")
    await test("Pay payment request", "POST", f"/api/v1/stores/{sid}/payment-requests/{prid}/pay", needs_wallet=True)

    # ── Pull Payments ──
    print("\n--- Pull Payments ---")
    data = await test("Create pull payment", "POST", f"/api/v1/stores/{sid}/pull-payments", body={
        "name": "Monthly Payout",
        "amount": 100.0,
        "currency": "BEAM",
        "autoApproveClaims": False,
    })
    if data:
        state["pp_id"] = data.get("id")

    ppid = state["pp_id"]
    await test("Get pull payment (public)", "GET", f"/api/v1/pull-payments/{ppid}")
    await test("List pull payments", "GET", f"/api/v1/stores/{sid}/pull-payments")

    # Payout (use a valid-format address for testing)
    test_addr = "a" * 64
    data = await test("Create payout", "POST", f"/api/v1/pull-payments/{ppid}/payouts", body={
        "destination": test_addr,
        "amount": 5.0,
    })
    if data:
        state["payout_id"] = data.get("id")

    poid = state["payout_id"]
    await test("List payouts", "GET", f"/api/v1/pull-payments/{ppid}/payouts")

    if poid:
        await test("Approve payout", "POST", f"/api/v1/stores/{sid}/payouts/{poid}/approve")
        await test("Cancel payout", "POST", f"/api/v1/stores/{sid}/payouts/{poid}/cancel")

    # ── Access control ──
    # Every store shares the server's one wallet: strangers must not be able to sign
    # up, store users must not reach other stores, and only the admin may spend.
    print("\n--- Access Control ---")
    await test("Open sign-up is closed", "POST", "/api/v1/users", expected_status=403, anonymous=True,
               body={"email": f"stranger_{int(time.time())}@beam.test", "password": "testpass123"})
    member = await test("Admin adds a store user", "POST", "/api/v1/users",
                        body={"email": f"member_{int(time.time())}@beam.test", "password": "testpass123"})
    if member:
        mt = member["token"]
        def not_admin(d):
            assert "ServerAdmin" not in d["roles"], d["roles"]

        await test("Store user is not an admin", "GET", "/api/v1/users/me", bearer=mt, check=not_admin)
        await test("Store user cannot add users", "POST", "/api/v1/users", expected_status=403, bearer=mt,
                   body={"email": f"x_{int(time.time())}@beam.test", "password": "testpass123"})
        for name, method, path in [
            ("read admin's store", "GET", f"/api/v1/stores/{sid}"),
            ("list admin's invoices", "GET", f"/api/v1/stores/{sid}/invoices"),
            ("list admin's webhooks", "GET", f"/api/v1/stores/{sid}/webhooks"),
            ("read admin's webhook deliveries", "GET", f"/api/v1/stores/{sid}/webhooks/{wid}/deliveries"),
            ("list admin's payment requests", "GET", f"/api/v1/stores/{sid}/payment-requests"),
            ("list admin's pull payments", "GET", f"/api/v1/stores/{sid}/pull-payments"),
        ]:
            await test(f"Store user cannot {name}", method, path, expected_status=403, bearer=mt)
        own = await test("Store user creates own store", "POST", "/api/v1/stores", bearer=mt, body={"name": "Member Shop"})
        if own:
            osid = own["id"]
            await test("Store user lists own invoices", "GET", f"/api/v1/stores/{osid}/invoices", bearer=mt)
            await test("Store user cannot send from the wallet", "POST",
                       f"/api/v1/stores/{osid}/payment-methods/BEAM/wallet/send", expected_status=403, bearer=mt,
                       body={"destination": "a" * 66, "amount": 1.0})
            await test("Store user cannot read wallet history", "GET",
                       f"/api/v1/stores/{osid}/payment-methods/BEAM/wallet/transactions", expected_status=403, bearer=mt)
            await test("Store user cannot create a pull payment", "POST", f"/api/v1/stores/{osid}/pull-payments",
                       expected_status=403, bearer=mt, body={"name": "x", "amount": 1.0, "currency": "BEAM"})
            mkey = await test("Store user creates invoice key", "POST", "/api/v1/api-keys", bearer=mt,
                              body={"permissions": ["btcpay.store.canviewinvoices"]})
            if mkey:
                await test("Store user's key cannot reach admin's store", "GET", f"/api/v1/stores/{sid}/invoices",
                           expected_status=403, api_key=mkey["apiKey"])
    await test("Wallet send needs an existing store", "POST",
               "/api/v1/stores/no-such-store/payment-methods/BEAM/wallet/send", expected_status=404,
               body={"destination": "a" * 66, "amount": 1.0})

    # Claims sent at the same moment must not take more than the pull payment holds.
    capped = await test("Create capped pull payment", "POST", f"/api/v1/stores/{sid}/pull-payments", body={
        "name": "Capped", "amount": 10.0, "currency": "BEAM", "autoApproveClaims": False,
    })
    if capped:
        url = f"{BASE_URL}/api/v1/pull-payments/{capped['id']}/payouts"
        async with httpx.AsyncClient(timeout=30) as client:
            rs = await asyncio.gather(*[
                client.post(url, json={"destination": "a" * 64, "amount": 3.0}) for _ in range(8)
            ])
        ok = [r for r in rs if r.status_code == 200]
        if len(ok) == 3:
            passed += 1
            print("  [OK]   Concurrent claims stop at the pull payment amount")
        else:
            failed += 1
            errors.append(f"FAIL concurrent claims: {len(ok)} of 8 accepted, expected 3")
            print(f"  [FAIL] Concurrent claims ({len(ok)} accepted)")
        if ok:
            po = ok[0].json()["id"]
            await test("Cancel a claim", "POST", f"/api/v1/stores/{sid}/payouts/{po}/cancel")
            await test("Cancel the same claim again", "POST", f"/api/v1/stores/{sid}/payouts/{po}/cancel",
                       expected_status=422)

    # ── Wallet ──
    print("\n--- Store Wallet ---")
    await test("Get wallet info", "GET", f"/api/v1/stores/{sid}/payment-methods/BEAM/wallet", needs_wallet=True)
    await test("Get receive address", "GET", f"/api/v1/stores/{sid}/payment-methods/BEAM/wallet/address", needs_wallet=True)
    await test("Wallet transactions", "GET", f"/api/v1/stores/{sid}/payment-methods/BEAM/wallet/transactions", needs_wallet=True)
    await test("Wallet UTXOs", "GET", f"/api/v1/stores/{sid}/payment-methods/BEAM/wallet/utxos", needs_wallet=True)

    # ── Notifications ──
    print("\n--- Notifications ---")
    await test("List notifications", "GET", "/api/v1/users/me/notifications")

    # ── Invoice lifecycle ──
    print("\n--- Invoice Lifecycle ---")
    # Mark as invalid
    data2 = await test("Create invoice for lifecycle", "POST", f"/api/v1/stores/{sid}/invoices", body={
        "amount": 0.5,
        "currency": "BEAM",
        "orderId": "LIFECYCLE-001",
    }, needs_wallet=True)
    if data2:
        lid = data2["id"]
        await test("Mark invoice invalid", "POST", f"/api/v1/stores/{sid}/invoices/{lid}/status", body={
            "status": "Invalid",
        })
        # Cannot transition from Invalid
        await test("Cannot re-settle invalid", "POST", f"/api/v1/stores/{sid}/invoices/{lid}/status",
                    expected_status=422, body={"status": "Settled"})

    # ── Cleanup ──
    print("\n--- Cleanup ---")
    if wid:
        await test("Delete webhook", "DELETE", f"/api/v1/stores/{sid}/webhooks/{wid}")
    if prid:
        await test("Delete payment request", "DELETE", f"/api/v1/stores/{sid}/payment-requests/{prid}")
    if ppid:
        await test("Archive pull payment", "DELETE", f"/api/v1/stores/{sid}/pull-payments/{ppid}")

    # Don't delete store - keep for manual testing

    # Archive/unarchive (needs_wallet for iid)
    if iid:
        await test("Archive invoice", "DELETE", f"/api/v1/stores/{sid}/invoices/{iid}", needs_wallet=True)
        await test("Unarchive invoice", "POST", f"/api/v1/stores/{sid}/invoices/{iid}/unarchive", needs_wallet=True)

    # ── Summary ──
    print("\n" + "=" * 60)
    print(f"Results: {passed} passed, {failed} failed, {skipped} skipped (wallet)")
    if not wallet_available:
        print("  NOTE: BEAM wallet not running - wallet-dependent tests skipped")
    if errors:
        print("\nFailures:")
        for e in errors:
            print(f"  - {e}")
    print("=" * 60)

    return failed == 0


if __name__ == "__main__":
    success = asyncio.run(run_tests())
    sys.exit(0 if success else 1)
