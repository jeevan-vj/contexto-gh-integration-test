# Order Management - Known Issues and Resolutions

## Issue: OMS-001 - Orders Stuck in PROCESSING State
**Severity:** High
**Status:** Resolved in v4.5.0
**Affected Versions:** v4.3.0 - v4.4.9

### Symptoms
- Orders remain in PROCESSING for more than 24 hours
- Warehouse shows order as shipped but OMS not updated
- Customer receives no shipping notification

### Root Cause
Webhook from warehouse management system failing silently due to SSL certificate mismatch.

### Resolution
1. Update SSL certificates on webhook endpoint
2. Enable webhook retry mechanism:
```yaml
webhooks:
  retry_enabled: true
  max_retries: 5
  retry_delay_seconds: 60
```
3. Add webhook health monitoring

### Manual Fix for Stuck Orders
```sql
UPDATE orders 
SET status = 'SHIPPED', 
    shipped_at = NOW(),
    tracking_number = 'MANUAL_UPDATE'
WHERE order_id = 'ORD-XXXXX' 
AND status = 'PROCESSING';
```

---

## Issue: OMS-002 - Duplicate Order Creation
**Severity:** Critical
**Status:** Resolved in v4.4.0
**Affected Versions:** v4.0.0 - v4.3.9

### Symptoms
- Same order created multiple times
- Customer charged multiple times
- Inventory over-reserved

### Root Cause
Race condition when customer double-clicks "Place Order" button.

### Resolution
1. Implement frontend debouncing (300ms)
2. Add server-side idempotency check:
```python
@app.post("/orders")
async def create_order(order: OrderCreate, idempotency_key: str):
    existing = await get_order_by_idempotency_key(idempotency_key)
    if existing:
        return existing
    return await create_new_order(order, idempotency_key)
```
3. Disable submit button after first click

---

## Issue: OMS-003 - Inventory Not Released on Cancellation
**Severity:** High
**Status:** Open - Workaround Available
**Affected Versions:** v4.5.0

### Symptoms
- Cancelled orders still holding inventory reservation
- Products showing "Out of Stock" incorrectly
- Inventory count mismatch between OMS and warehouse

### Root Cause
Async inventory release job failing for orders with split shipments.

### Workaround
Run manual inventory reconciliation:
```bash
python manage.py reconcile_inventory --order-id ORD-XXXXX
```

Or via API:
```
POST /api/v4/admin/inventory/reconcile
{
  "order_id": "ORD-XXXXX"
}
```

### Permanent Fix (Coming in v4.5.1)
- Synchronous inventory release on cancellation
- Automatic reconciliation job every 6 hours

---

## Issue: OMS-004 - Order Search Slow for Large Date Ranges
**Severity:** Medium
**Status:** Known Limitation

### Symptoms
- Order search taking > 30 seconds
- Timeout errors for date ranges > 90 days
- Admin dashboard unresponsive

### Root Cause
Missing database index on created_at column for large tables.

### Resolution
Add composite index:
```sql
CREATE INDEX idx_orders_tenant_created 
ON orders (tenant_id, created_at DESC);
```

### Workaround
- Limit search to 30-day ranges
- Use order ID search instead of date range
- Export to CSV for large reports

---

## Issue: OMS-005 - Email Notifications Delayed During Peak Hours
**Severity:** Low
**Status:** Resolved in v4.4.5
**Affected Versions:** v4.0.0 - v4.4.4

### Symptoms
- Order confirmation emails delayed by 10+ minutes
- Shipping notifications arriving after delivery
- Customer complaints about missing emails

### Root Cause
Email queue overwhelmed during flash sales.

### Resolution
1. Upgrade to dedicated email service (SendGrid/SES)
2. Implement priority queue for transactional emails
3. Configure email rate limiting:
```yaml
email:
  rate_limit: 1000/minute
  priority_queue: true
  transactional_priority: high
```
