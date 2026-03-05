# Inventory Management System Specifications

## Overview
ShopMax Inventory System (SIS) v2.8 manages product stock levels across multiple warehouses and sales channels.

## Key Features
- Real-time inventory tracking
- Multi-warehouse support
- Safety stock management
- Automatic reorder points
- Channel-specific allocation

## Inventory Types
1. **Available** - Ready for sale
2. **Reserved** - Held for pending orders
3. **Damaged** - Cannot be sold
4. **In Transit** - Moving between warehouses
5. **Backordered** - Ordered from supplier

## Stock Calculation
```
Sellable Stock = Available - Reserved - Safety Stock
```

## API Endpoints

### Get Stock Level
```
GET /api/v2/inventory/{sku}
```
Response:
```json
{
  "sku": "PROD-12345",
  "warehouses": [
    {
      "warehouse_id": "WH-EAST",
      "available": 150,
      "reserved": 25,
      "safety_stock": 20,
      "sellable": 105
    }
  ],
  "total_sellable": 105
}
```

### Reserve Stock
```
POST /api/v2/inventory/reserve
```
Request:
```json
{
  "sku": "PROD-12345",
  "quantity": 5,
  "order_id": "ORD-123456",
  "warehouse_id": "WH-EAST"  // optional
}
```

### Release Reservation
```
POST /api/v2/inventory/release
```

### Adjust Stock
```
POST /api/v2/inventory/adjust
```
Adjustment reasons:
- RECEIVED - New stock from supplier
- DAMAGED - Stock marked as damaged
- CYCLE_COUNT - Physical count adjustment
- RETURN - Customer return
- TRANSFER - Inter-warehouse transfer

## Warehouse Configuration
```yaml
warehouses:
  WH-EAST:
    location: "New Jersey"
    priority: 1
    shipping_zones: ["US-EAST", "US-CENTRAL"]
  WH-WEST:
    location: "California"
    priority: 2
    shipping_zones: ["US-WEST"]
  WH-INTL:
    location: "Netherlands"
    priority: 3
    shipping_zones: ["EU", "UK"]
```

## Safety Stock Rules
- Default: 10% of average monthly sales
- High-demand products: 20%
- Seasonal products: Variable by season
- Minimum safety stock: 5 units

## Reorder Points
```
Reorder Point = (Average Daily Sales × Lead Time) + Safety Stock
```

Example:
- Average daily sales: 10 units
- Lead time: 14 days
- Safety stock: 20 units
- Reorder point: (10 × 14) + 20 = 160 units

## Stock Sync
- Real-time sync with all sales channels
- Sync frequency: Every 5 minutes
- Full reconciliation: Daily at 2 AM UTC

## Overselling Prevention
1. Pessimistic locking on stock updates
2. Real-time channel sync
3. Buffer stock percentage (configurable)
4. Automatic listing deactivation at 0 stock
