# Customer Portal Specifications

## Overview
ShopMax Customer Portal v5.0 provides self-service capabilities for customers including account management, order tracking, and support requests.

## Features

### Account Management
- Profile updates (name, email, phone)
- Password reset
- Address book management
- Payment method storage
- Communication preferences

### Order Management
- View order history
- Track shipments
- Download invoices
- Request returns/exchanges
- Cancel orders (within allowed window)

### Support
- Submit support tickets
- Live chat (business hours)
- FAQ/Knowledge base
- Order-specific inquiries

## Authentication

### Login Methods
1. Email + Password
2. Social login (Google, Facebook, Apple)
3. Magic link (passwordless)
4. Two-factor authentication (optional)

### Password Requirements
- Minimum 8 characters
- At least one uppercase letter
- At least one number
- At least one special character
- Cannot reuse last 5 passwords

### Session Management
- Session timeout: 30 minutes (inactive)
- Maximum concurrent sessions: 5
- Force logout on password change

## Password Reset Flow
1. User clicks "Forgot Password"
2. Enter email address
3. System sends reset link (valid for 1 hour)
4. User clicks link, enters new password
5. All existing sessions invalidated
6. Confirmation email sent

### Reset Link Format
```
https://shopmax.com/reset-password?token={jwt_token}
```

Token contains:
- User ID (encrypted)
- Expiration timestamp
- Request ID (for audit)

## API Endpoints

### Request Password Reset
```
POST /api/v5/auth/forgot-password
{
  "email": "customer@example.com"
}
```
Response: 200 OK (always, to prevent email enumeration)

### Reset Password
```
POST /api/v5/auth/reset-password
{
  "token": "eyJhbG...",
  "new_password": "NewSecurePass123!"
}
```

### Change Password (Authenticated)
```
POST /api/v5/auth/change-password
{
  "current_password": "OldPass123!",
  "new_password": "NewPass456!"
}
```

## Return/Exchange Process

### Return Eligibility
- Within 30 days of delivery
- Item in original condition
- Original packaging preferred
- Some items non-returnable (underwear, swimwear, personalized)

### Return Flow
1. Customer initiates return in portal
2. Select items and reason
3. Choose: refund or exchange
4. Print prepaid shipping label
5. Ship item back
6. Warehouse receives and inspects
7. Refund processed (3-5 business days)

### Return Reasons
- Wrong size
- Defective/damaged
- Not as described
- Changed mind
- Received wrong item
- Better price found

## Support Ticket System

### Ticket Categories
- Order Issues
- Payment Problems
- Shipping/Delivery
- Returns/Refunds
- Account Access
- Product Questions
- Technical Issues

### SLA by Priority
- Critical (payment/security): 1 hour response
- High (order issues): 4 hours response
- Medium (general inquiries): 24 hours response
- Low (feedback): 48 hours response

### Escalation Path
1. Tier 1: Customer Service Rep
2. Tier 2: Senior Support
3. Tier 3: Team Lead
4. Tier 4: Customer Experience Manager
