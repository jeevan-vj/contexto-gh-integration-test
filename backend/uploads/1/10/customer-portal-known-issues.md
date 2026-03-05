# Customer Portal - Known Issues and Resolutions

## Issue: CP-001 - Password Reset Email Not Received
**Severity:** High
**Status:** Resolved in v5.0.2
**Affected Versions:** v5.0.0 - v5.0.1

### Symptoms
- Customer requests password reset but no email received
- Email not in spam folder
- Customer cannot access account

### Root Cause
Email service rate limiting during high traffic periods.

### Resolution
1. Upgrade to v5.0.2
2. Implement email queue with retry:
```yaml
email:
  queue_enabled: true
  retry_attempts: 3
  retry_delay: 60
```
3. Add fallback email provider

### Troubleshooting Steps
1. Check email logs:
```bash
grep "password_reset" /var/log/email/send.log | grep "{customer_email}"
```
2. Verify email not bounced
3. Check spam filters
4. Resend reset email manually:
```
POST /api/v5/admin/auth/resend-reset
{"email": "customer@example.com"}
```

### Customer Workaround
- Try again after 5 minutes
- Check spam/junk folder
- Use social login if available
- Contact support for manual reset

---

## Issue: CP-002 - Social Login Failing After Browser Update
**Severity:** Medium
**Status:** Resolved in v5.0.3
**Affected Versions:** v5.0.0 - v5.0.2

### Symptoms
- Google/Facebook login button clicks but nothing happens
- Console shows "popup blocked" error
- Works in incognito mode

### Root Cause
Third-party cookie restrictions in updated browsers.

### Resolution
1. Upgrade to v5.0.3 (uses redirect flow instead of popup)
2. Update OAuth configuration:
```yaml
oauth:
  flow: redirect  # Changed from popup
  callback_url: "https://shopmax.com/auth/callback"
```

### Customer Workaround
- Allow popups for shopmax.com
- Try different browser
- Use email/password login

---

## Issue: CP-003 - Order History Loading Slowly
**Severity:** Medium
**Status:** Open - Optimization Planned
**Affected Versions:** All versions

### Symptoms
- Order history page takes 10+ seconds to load
- Timeout errors for customers with 100+ orders
- Page crashes on mobile devices

### Root Cause
Loading all orders without pagination.

### Workaround
1. Enable pagination (coming in v5.1):
```
GET /api/v5/orders?page=1&limit=20
```
2. Implement lazy loading for order details
3. Cache recent orders

### Temporary Fix
Limit displayed orders to last 50:
```javascript
const orders = await getOrders({ limit: 50, sort: 'desc' });
```

---

## Issue: CP-004 - Return Label Generation Failing
**Severity:** High
**Status:** Resolved in v5.0.1
**Affected Versions:** v5.0.0

### Symptoms
- "Generate Return Label" button shows error
- Error: "Unable to generate shipping label"
- Customer cannot return item

### Root Cause
Carrier API credentials expired.

### Resolution
1. Update carrier API credentials in config
2. Implement credential rotation:
```yaml
carriers:
  ups:
    api_key: ${UPS_API_KEY}
    api_secret: ${UPS_API_SECRET}
    credential_check_interval: 86400
```

### Manual Workaround
Generate label via admin panel:
1. Go to Admin > Returns > {return_id}
2. Click "Generate Label Manually"
3. Email label to customer

---

## Issue: CP-005 - Two-Factor Authentication Lockout
**Severity:** High
**Status:** Known Issue - Workaround Available
**Affected Versions:** All versions

### Symptoms
- Customer lost access to 2FA device
- Cannot login to account
- No backup codes saved

### Resolution Process
1. Customer contacts support with:
   - Account email
   - Last 4 digits of payment method
   - Recent order number
2. Support verifies identity
3. Admin disables 2FA:
```
POST /api/v5/admin/users/{user_id}/disable-2fa
{
  "reason": "Lost device - verified via support ticket #12345"
}
```
4. Customer logs in and re-enables 2FA

### Prevention
- Prompt users to save backup codes
- Offer multiple 2FA methods (app + SMS)
- Send reminder email about backup codes

---

## Issue: CP-006 - Address Validation Rejecting Valid Addresses
**Severity:** Medium
**Status:** Resolved in v5.0.4
**Affected Versions:** v5.0.0 - v5.0.3

### Symptoms
- Valid address marked as "undeliverable"
- Rural addresses frequently rejected
- PO Box addresses failing validation

### Root Cause
Address validation API too strict, not recognizing alternate formats.

### Resolution
1. Upgrade to v5.0.4
2. Enable fuzzy matching:
```yaml
address_validation:
  strict_mode: false
  fuzzy_match: true
  allow_po_box: true
```
3. Add manual override option for support team

### Workaround
Customer can:
- Try slightly different address format
- Remove apartment/unit number, add to line 2
- Contact support for manual address entry
