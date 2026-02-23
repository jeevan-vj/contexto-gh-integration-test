# Authentication Setup Guide

## Overview
This document describes how to configure authentication for the Acme Customer Portal.

## OAuth2 Configuration

### Step 1: Register Application
1. Go to Azure Portal > App Registrations
2. Click "New Registration"
3. Name: "Acme Customer Portal"
4. Redirect URI: `https://portal.acme.com/auth/callback`

### Step 2: Configure Client Credentials
After registration, note down:
- **Client ID**: Found in Overview section
- **Client Secret**: Generate in Certificates & Secrets
- **Tenant ID**: Found in Overview section

### Step 3: API Permissions
Add the following permissions:
- `User.Read` - Sign in and read user profile
- `openid` - Sign users in
- `profile` - View users' basic profile

### Environment Variables
```
AZURE_CLIENT_ID=your-client-id
AZURE_CLIENT_SECRET=your-client-secret
AZURE_TENANT_ID=your-tenant-id
```

## Troubleshooting

### Error: AADSTS50011 - Reply URL mismatch
**Cause**: The redirect URI in your app doesn't match Azure AD configuration.
**Solution**: Verify the redirect URI in Azure Portal matches exactly with your application.

### Error: AADSTS700016 - Application not found
**Cause**: The client ID is incorrect or the app was deleted.
**Solution**: Verify the client ID in your configuration matches the Azure AD app registration.

### Error: Token expired
**Cause**: Access tokens have a default lifetime of 1 hour.
**Solution**: Implement token refresh logic using the refresh token.

## Contact
For authentication issues, contact the Identity Team at identity@acme.com
