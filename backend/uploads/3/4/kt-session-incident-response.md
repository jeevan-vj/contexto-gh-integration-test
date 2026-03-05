# Knowledge Transfer: Incident Response Procedures

## Session Overview
**Date:** February 1, 2024
**Presenter:** Mike Rodriguez (SRE Lead)
**Audience:** Support & Engineering Teams
**Duration:** 1.5 hours

## Incident Severity Levels

### SEV-1 (Critical)
- Complete site outage
- Payment processing down
- Data breach/security incident
- Revenue impact > $10,000/hour

**Response Time:** Immediate (< 5 minutes)
**Escalation:** Page on-call engineer + management

### SEV-2 (High)
- Major feature unavailable (checkout, search)
- Significant performance degradation
- Partial outage (one region)
- Revenue impact > $1,000/hour

**Response Time:** < 15 minutes
**Escalation:** Page on-call engineer

### SEV-3 (Medium)
- Minor feature unavailable
- Intermittent errors (< 5% of requests)
- Non-critical integration failure

**Response Time:** < 1 hour
**Escalation:** Slack alert to engineering

### SEV-4 (Low)
- Cosmetic issues
- Minor bugs
- Single customer impact

**Response Time:** Next business day
**Escalation:** Ticket to engineering backlog

## Incident Response Process

### 1. Detection
- Automated monitoring alerts
- Customer reports
- Internal discovery

### 2. Triage
- Assess severity level
- Identify affected systems
- Page appropriate responders

### 3. Communication
- Update status page
- Notify stakeholders
- Prepare customer communication

### 4. Investigation
- Check recent deployments
- Review error logs
- Identify root cause

### 5. Mitigation
- Implement fix or rollback
- Verify resolution
- Monitor for recurrence

### 6. Resolution
- Confirm full recovery
- Update status page
- Close incident

### 7. Post-Mortem
- Document timeline
- Identify root cause
- Define action items
- Share learnings

## Common Incident Scenarios

### Scenario: Payment Gateway Down

**Symptoms:**
- All payments failing
- Error: "Payment service unavailable"
- Checkout conversion drops to 0%

**Immediate Actions:**
1. Check payment gateway status page
2. Verify API credentials valid
3. Check for recent deployments
4. Enable backup payment provider

**Communication Template:**
```
We're currently experiencing issues with payment processing. 
Our team is actively working on a resolution. 
You can still browse and add items to cart.
We expect to resolve this within [X] minutes.
```

**Rollback Steps:**
```bash
# Revert to previous payment service version
kubectl rollout undo deployment/payment-service

# Or switch to backup provider
kubectl set env deployment/payment-service PAYMENT_PROVIDER=backup
```

### Scenario: Database Connection Exhaustion

**Symptoms:**
- Slow page loads
- Intermittent 500 errors
- "Connection pool exhausted" in logs

**Immediate Actions:**
1. Check connection pool metrics
2. Identify long-running queries
3. Kill stuck connections
4. Scale up connection pool

**Commands:**
```sql
-- Find long-running queries
SELECT pid, now() - pg_stat_activity.query_start AS duration, query
FROM pg_stat_activity
WHERE state != 'idle'
ORDER BY duration DESC;

-- Kill stuck connection
SELECT pg_terminate_backend(pid);
```

### Scenario: CDN/Cache Issues

**Symptoms:**
- Images not loading
- Stale content displayed
- Mixed HTTP/HTTPS warnings

**Immediate Actions:**
1. Check CDN provider status
2. Purge cache for affected URLs
3. Verify origin server healthy
4. Check SSL certificate validity

**Cache Purge:**
```bash
# Purge specific URL
curl -X PURGE https://cdn.shopmax.com/images/product-123.jpg

# Purge all
curl -X POST https://api.cdn.com/purge-all -H "Authorization: Bearer $CDN_TOKEN"
```

## On-Call Responsibilities

### Before Shift
- Review recent incidents
- Check deployment calendar
- Verify pager is working
- Review runbooks

### During Shift
- Respond to pages within 5 minutes
- Acknowledge alerts promptly
- Document all actions taken
- Escalate when needed

### After Shift
- Hand off open incidents
- Update documentation
- Complete incident reports

## Useful Commands

### Check Service Health
```bash
# All services
kubectl get pods -n production

# Specific service
kubectl describe pod payment-service-xxx -n production

# Logs
kubectl logs -f deployment/payment-service -n production
```

### Database Health
```bash
# Connection count
psql -c "SELECT count(*) FROM pg_stat_activity;"

# Replication lag
psql -c "SELECT now() - pg_last_xact_replay_timestamp() AS replication_lag;"
```

### Quick Rollback
```bash
# List recent deployments
kubectl rollout history deployment/api-server

# Rollback to previous
kubectl rollout undo deployment/api-server

# Rollback to specific version
kubectl rollout undo deployment/api-server --to-revision=42
```

## Contact Information

### Escalation Contacts
- **On-Call Engineer:** PagerDuty rotation
- **Engineering Manager:** @eng-manager (Slack)
- **VP Engineering:** For SEV-1 only
- **Security Team:** security@shopmax.com

### External Contacts
- **Payment Gateway Support:** 1-800-PAY-HELP
- **CDN Support:** support@cdnprovider.com
- **Cloud Provider:** AWS Support Case
