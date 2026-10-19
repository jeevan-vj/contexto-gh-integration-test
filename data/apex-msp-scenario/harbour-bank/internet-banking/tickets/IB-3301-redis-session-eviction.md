# Jira Issue IB-3301 (Resolved)

**Type:** Incident  
**Project:** IB  
**Priority:** High  
**Status:** Done  
**Resolved:** 2026-03-12  
**Labels:** internet-banking, session-store, resolved

## Summary

Retail users signed out after 2–3 minutes — Redis `session-store` eviction

## Description

Internet Banking sessions disappeared under weekday peak. Redis `session-store` hit `REDIS_MAXMEMORY=512mb` with `allkeys-lru`, deleting live session keys.

## Fix applied

1. `REDIS_MAXMEMORY=4gb`
2. Policy `volatile-ttl`
3. `session_ttl_seconds=1800`

## Validation

Forced re-login rate returned to baseline. Not related to other Harbour Bank systems.
