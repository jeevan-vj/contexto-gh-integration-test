# Payment Gateway Integration Specifications

## Overview
ShopMax Payment Gateway (SPG) v3.2 handles all payment processing for the e-commerce platform. It supports multiple payment methods and integrates with major payment providers.

## Supported Payment Methods
- Credit/Debit Cards (Visa, MasterCard, Amex, Discover)
- PayPal
- Apple Pay
- Google Pay
- Buy Now Pay Later (Afterpay, Klarna)
- Bank Transfer (ACH)

## API Endpoints

### Process Payment
```
POST /api/v3/payments/process
```
Request Body:
```json
{
  "order_id": "ORD-123456",
  "amount": 99.99,
  "currency": "USD",
  "payment_method": "credit_card",
  "card_token": "tok_xxx",
  "billing_address": {...}
}
```

Response Codes:
- 200: Payment successful
- 402: Payment declined
- 422: Invalid card details
- 500: Gateway error

### Refund Payment
```
POST /api/v3/payments/refund
```
- Full refunds: Set `amount` to original transaction amount
- Partial refunds: Set `amount` to desired refund amount
- Refunds take 5-10 business days to appear on customer statement

## Configuration Settings

### Timeout Settings
- Connection timeout: 30 seconds
- Read timeout: 60 seconds
- Retry attempts: 3

### Fraud Detection
- AVS (Address Verification System) enabled by default
- CVV verification required for all card transactions
- 3D Secure 2.0 supported for high-risk transactions
- Velocity checks: Max 5 transactions per card per hour

## Environment Variables
```
PAYMENT_GATEWAY_API_KEY=pk_live_xxx
PAYMENT_GATEWAY_SECRET=sk_live_xxx
PAYMENT_GATEWAY_WEBHOOK_SECRET=whsec_xxx
PAYMENT_GATEWAY_MODE=production
```

## Webhook Events
- `payment.completed` - Payment successfully processed
- `payment.failed` - Payment attempt failed
- `payment.refunded` - Refund processed
- `payment.disputed` - Chargeback initiated

## Rate Limits
- 100 requests per second per merchant
- 10,000 requests per day for sandbox environment
