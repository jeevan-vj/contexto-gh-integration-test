# Inventory System - Known Issues and Resolutions

## Issue: INV-001 - Negative Stock Levels
**Severity:** Critical
**Status:** Resolved in v2.8.0
**Affected Versions:** v2.5.0 - v2.7.9

### Symptoms
- Stock showing negative values
- Orders placed for out-of-stock items
- Customer complaints about cancelled orders

### Root Cause
Race condition in concurrent stock reservation when multiple orders placed simultaneously.

### Resolution
1. Upgrade to v2.8.0 which implements optimistic locking
2. Add database-level constraint:
```sql
ALTER TABLE inventory 
ADD CONSTRAINT positive_stock 
CHECK (available >= 0);
```
3. Enable stock reservation queue:
```yaml
inventory:
  reservation_mode: queued
  queue_timeout_ms: 5000
```

### Recovery Steps
1. Identify negative stock items:
```sql
SELECT sku, available FROM inventory WHERE available < 0;
```
2. Run stock reconciliation
3. Cancel unfulfillable orders
4. Notify affected customers

---

## Issue: INV-002 - Stock Sync Delay with Marketplace Channels
**Severity:** High
**Status:** Open - Workaround Available
**Affected Versions:** All versions

### Symptoms
- Amazon/eBay showing different stock than website
- Overselling on marketplace channels
- Sync lag of 15+ minutes during peak hours

### Root Cause
API rate limits on marketplace platforms throttling sync requests.

### Workaround
1. Implement buffer stock for marketplaces:
```yaml
channels:
  amazon:
    buffer_percentage: 10
  ebay:
    buffer_percentage: 15
```
2. Prioritize stock updates for low-stock items
3. Use marketplace-specific inventory pools

### Best Practice
Reserve 10-15% of stock as buffer for each marketplace to prevent overselling during sync delays.

---

## Issue: INV-003 - Warehouse Transfer Not Updating Source Stock
**Severity:** High
**Status:** Resolved in v2.7.5
**Affected Versions:** v2.6.0 - v2.7.4

### Symptoms
- Stock transferred but source warehouse still shows original quantity
- Double-counting of inventory
- Incorrect total stock reports

### Root Cause
Transfer completion webhook not triggering source warehouse deduction.

### Resolution
1. Upgrade to v2.7.5+
2. Verify webhook configuration:
```yaml
webhooks:
  transfer_complete:
    url: "https://api.shopmax.com/inventory/transfer/complete"
    events: ["TRANSFER_SHIPPED", "TRANSFER_RECEIVED"]
```

### Manual Fix
```sql
-- Deduct from source warehouse
UPDATE inventory 
SET available = available - {quantity},
    in_transit = in_transit - {quantity}
WHERE sku = '{sku}' AND warehouse_id = '{source_warehouse}';
```

---

## Issue: INV-004 - Safety Stock Not Respected During Flash Sales
**Severity:** Medium
**Status:** Resolved in v2.8.0
**Affected Versions:** v2.0.0 - v2.7.9

### Symptoms
- Stock dropping below safety stock level
- Reorder alerts not triggered
- Stockouts during high-demand periods

### Root Cause
Safety stock check bypassed when order volume exceeds 100 orders/minute.

### Resolution
1. Upgrade to v2.8.0
2. Enable strict safety stock mode:
```yaml
inventory:
  safety_stock:
    strict_mode: true
    bypass_threshold: 0  # Never bypass
```

### Workaround (Pre-v2.8.0)
Increase safety stock levels before flash sales:
```
POST /api/v2/inventory/bulk-update
{
  "updates": [
    {"sku": "FLASH-ITEM-1", "safety_stock": 50},
    {"sku": "FLASH-ITEM-2", "safety_stock": 100}
  ]
}
```

---

## Issue: INV-005 - Cycle Count Discrepancies
**Severity:** Medium
**Status:** Known Limitation

### Symptoms
- Physical count doesn't match system count
- Variance reports showing consistent discrepancies
- Shrinkage higher than industry average

### Common Causes
1. Returns not properly processed
2. Damaged items not marked
3. Theft/shrinkage
4. Receiving errors

### Resolution Steps
1. Run variance report:
```
GET /api/v2/inventory/variance-report?warehouse_id=WH-EAST
```
2. Investigate items with >5% variance
3. Adjust stock with proper reason codes
4. Implement barcode scanning for all movements

### Best Practices
- Conduct cycle counts weekly for high-value items
- Full physical inventory quarterly
- Investigate variances >2% immediately
- Train staff on proper receiving procedures
