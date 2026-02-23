# API Integration Guide

## Overview
This document describes how to integrate with the Acme Customer Portal API.

## Base URLs

| Environment | Base URL |
|-------------|----------|
| Production  | https://api.acme.com/v1 |
| Staging     | https://api-staging.acme.com/v1 |
| Development | http://localhost:8000/api |

## Authentication

All API requests require a Bearer token in the Authorization header:

```
Authorization: Bearer <access_token>
```

### Obtaining Access Token
```bash
curl -X POST https://api.acme.com/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email": "user@example.com", "password": "secret"}'
```

Response:
```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIs...",
  "token_type": "bearer"
}
```

## Endpoints

### GET /customers
List all customers for the authenticated user's tenant.

**Response:**
```json
{
  "customers": [
    {"id": 1, "name": "Customer A", "status": "active"},
    {"id": 2, "name": "Customer B", "status": "inactive"}
  ]
}
```

### POST /tickets
Create a support ticket.

**Request:**
```json
{
  "customer_id": 1,
  "subject": "Login issue",
  "description": "User cannot log in",
  "priority": "high"
}
```

### GET /tickets/{id}
Get ticket details by ID.

## Rate Limiting

API requests are rate limited:
- **Standard tier**: 100 requests per minute
- **Premium tier**: 1000 requests per minute

When rate limited, you'll receive a 429 status code with a `Retry-After` header.

## Error Handling

### Common Error Codes

| Code | Description | Solution |
|------|-------------|----------|
| 400  | Bad Request | Check request body format |
| 401  | Unauthorized | Refresh your access token |
| 403  | Forbidden | User lacks permission |
| 404  | Not Found | Resource doesn't exist |
| 429  | Rate Limited | Wait and retry |
| 500  | Server Error | Contact support |

## Webhooks

Configure webhooks to receive real-time notifications:

1. Go to Settings > Webhooks
2. Add endpoint URL
3. Select events to subscribe to
4. Save and test

### Webhook Events
- `ticket.created` - New ticket created
- `ticket.updated` - Ticket status changed
- `customer.created` - New customer added

## SDKs

Official SDKs available:
- Python: `pip install acme-sdk`
- Node.js: `npm install @acme/sdk`
- .NET: `dotnet add package Acme.SDK`

## Contact
For API support, contact api-support@acme.com
