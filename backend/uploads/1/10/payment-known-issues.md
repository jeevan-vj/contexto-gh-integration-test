# Payment Gateway - Known Issues and Resolutions

## Issue: PG-001 - Payment Timeout on High Traffic
**Severity:** High
**Status:** Resolved in v3.2.1
**Affected Versions:** v3.0.0 - v3.2.0

### Symptoms
- Payments timing out during flash sales or peak hours
- Error message: "Gateway timeout - please try again"
- Transaction stuck in "pending" state

### Root Cause
Connection pool exhaustion when concurrent transactions exceed 500/second.

### Resolution
1. Upgrade to Payment Gateway v3.2.1 or later
2. Increase connection pool size in config:
```yaml
payment_gateway:
  pool_size: 100
  max_overflow: 50
  pool_timeout: 30
```
3. Enable connection pooling retry:
```
PAYMENT_POOL_RETRY_ENABLED=true
PAYMENT_POOL_RETRY_COUNT=3
```

### Workaround (if upgrade not possible)
Implement client-side retry with exponential backoff:
- First retry: 1 second
- Second retry: 2 seconds
- Third retry: 4 seconds

---

## Issue: PG-002 - Duplicate Charges on Network Retry
**Severity:** Critical
**Status:** Resolved in v3.1.5
**Affected Versions:** v3.0.0 - v3.1.4

### Symptoms
- Customer charged multiple times for single order
- Multiple transaction IDs for same order_id
- Refund requests from customers

### Root Cause
Idempotency key not being validated on retry requests.

### Resolution
Always include idempotency key in payment requests:
```json
{
  "idempotency_key": "order_ORD-123456_attempt_1",
  "order_id": "ORD-123456",
  "amount": 99.99
}
```

### Prevention
1. Generate unique idempotency key per payment attempt
2. Store idempotency key in database before API call
3. Check for existing successful transaction before retry

---

## Issue: PG-003 - Apple Pay Button Not Appearing on Safari
**Severity:** Medium
**Status:** Open
**Affected Versions:** All versions

### Symptoms
- Apple Pay button not visible on Safari browser
- Works fine on Chrome and Firefox
- No JavaScript errors in console

### Root Cause
Apple Pay requires HTTPS and valid merchant certificate.

### Resolution
1. Ensure site is served over HTTPS
2. Verify Apple Pay merchant certificate is valid:
```bash
openssl x509 -in merchant.pem -text -noout
```
3. Check domain is registered in Apple Developer Portal
4. Verify merchant ID matches configuration:
```
APPLE_PAY_MERCHANT_ID=merchant.com.shopmax.pay
```

### Troubleshooting Steps
1. Check Safari console for Apple Pay errors
2. Verify `window.ApplePaySession` is available
3. Test with `ApplePaySession.canMakePayments()`

---

## Issue: PG-004 - 3D Secure Challenge Not Loading
**Severity:** High
**Status:** Resolved in v3.2.0
**Affected Versions:** v3.1.0 - v3.1.9

### Symptoms
- 3D Secure iframe shows blank white screen
- Payment stuck at authentication step
- Customer cannot complete purchase

### Root Cause
Content Security Policy blocking iframe from card issuer domain.

### Resolution
Update CSP headers to allow 3DS domains:
```
Content-Security-Policy: frame-src 'self' https://*.visa.com https://*.mastercard.com https://*.americanexpress.com;
```

---

## Issue: PG-005 - Refund Failing for Transactions Over 30 Days
**Severity:** Medium
**Status:** Known Limitation

### Symptoms
- Refund API returns error 422
- Error message: "Transaction too old for refund"

### Root Cause
Payment processor limitation - refunds only allowed within 30 days.

### Resolution
For transactions older than 30 days:
1. Process as store credit instead of card refund
2. Or issue manual bank transfer refund
3. Contact payment processor for exception handling

### Workaround
```python
if transaction_age_days > 30:
    issue_store_credit(customer_id, amount)
else:
    process_card_refund(transaction_id, amount)
```
