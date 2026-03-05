# Order Management System Specifications

## Overview
The Order Management System (OMS) handles the complete order lifecycle from placement to fulfillment. Version 4.5.0 is currently in production.

## Order States
1. **PENDING** - Order created, awaiting payment
2. **CONFIRMED** - Payment received, ready for processing
3. **PROCESSING** - Order being prepared/picked
4. **SHIPPED** - Order handed to carrier
5. **DELIVERED** - Order delivered to customer
6. **CANCELLED** - Order cancelled
7. **REFUNDED** - Order refunded

## State Transitions
```
PENDING → CONFIRMED (payment success)
PENDING → CANCELLED (payment failed/timeout)
CONFIRMED → PROCESSING (warehouse picks order)
CONFIRMED → CANCELLED (customer request within 1 hour)
PROCESSING → SHIPPED (carrier pickup)
PROCESSING → CANCELLED (out of stock - rare)
SHIPPED → DELIVERED (carrier confirmation)
DELIVERED → REFUNDED (return processed)
```

## API Endpoints

### Create Order
```
POST /api/v4/orders
```
Required fields:
- customer_id
- items[] (product_id, quantity, price)
- shipping_address
- billing_address

### Get Order Status
```
GET /api/v4/orders/{order_id}
```

### Update Order
```
PATCH /api/v4/orders/{order_id}
```
Allowed updates by state:
- PENDING: shipping_address, items
- CONFIRMED: shipping_address (within 1 hour)
- PROCESSING: No updates allowed
- SHIPPED: No updates allowed

### Cancel Order
```
POST /api/v4/orders/{order_id}/cancel
```
Cancellation rules:
- PENDING: Always allowed
- CONFIRMED: Allowed within 1 hour of confirmation
- PROCESSING: Requires manager approval
- SHIPPED: Not allowed (must process as return)

## Order Splitting
Orders may be split when:
- Items ship from different warehouses
- Some items are backordered
- Partial fulfillment requested

Split order IDs follow pattern: `ORD-123456-A`, `ORD-123456-B`

## Inventory Reservation
- Inventory reserved on order CONFIRMED
- Reservation timeout: 72 hours
- Auto-cancel if not shipped within timeout

## Notifications
Email notifications sent at:
- Order confirmed
- Order shipped (with tracking)
- Order delivered
- Order cancelled
- Refund processed

## SLA Requirements
- Order confirmation: < 5 seconds
- Order processing start: < 4 hours
- Shipping label generation: < 1 hour after processing
- Customer notification: < 1 minute after state change
