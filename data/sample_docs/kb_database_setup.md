# Database Configuration Guide

## Overview
This guide covers PostgreSQL database setup for the Acme Customer Portal.

## Connection Settings

### Production Environment
```
Host: db.acme.internal
Port: 5432
Database: acme_portal
Username: portal_app
SSL Mode: require
```

### Staging Environment
```
Host: db-staging.acme.internal
Port: 5432
Database: acme_portal_staging
Username: portal_app_staging
SSL Mode: require
```

## Connection Pooling

We use PgBouncer for connection pooling:
- **Pool Mode**: Transaction
- **Max Connections**: 100
- **Default Pool Size**: 20

### Configuration
```
[databases]
acme_portal = host=db.acme.internal port=5432 dbname=acme_portal

[pgbouncer]
pool_mode = transaction
max_client_conn = 100
default_pool_size = 20
```

## Common Issues

### Error: Too many connections
**Cause**: Application is opening too many database connections.
**Solution**: 
1. Ensure connection pooling is enabled
2. Check for connection leaks in the code
3. Increase PgBouncer pool size if needed

### Error: Connection timeout
**Cause**: Database server is unreachable or overloaded.
**Solution**:
1. Check network connectivity to database server
2. Verify firewall rules allow port 5432
3. Check database server health and load

### Error: SSL connection required
**Cause**: Database requires SSL but client isn't using it.
**Solution**: Add `sslmode=require` to connection string.

## Backup and Recovery

Daily backups are taken at 2:00 AM UTC and retained for 30 days.

### Restore Procedure
1. Contact DBA team with restore request
2. Specify point-in-time or backup date
3. DBA will restore to staging for verification
4. After verification, restore to production

## Contact
For database issues, contact DBA Team at dba@acme.com
