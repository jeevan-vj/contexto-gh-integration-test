# Jira Issue MH-2201 (Resolved)

**Type:** Incident  
**Project:** MH  
**Priority:** High  
**Status:** Done  
**Resolved:** 2026-01-19  
**Labels:** patient-portal, saml, clock-skew, resolved

## Summary

Patient Portal SSO rejected — IdP `NotOnOrAfter` clock-skew

## Description

Morning clinic surge: patients could not complete SSO. Portal rejected assertions with `Conditions/NotOnOrAfter failed`. IdP host had drifted +95s. NHI-lookup itself was healthy.

## Fix applied

1. Restored NTP on IdP
2. Set `SAML_CLOCK_SKEW_SECONDS=120` on the portal
3. Kept signature validation on

## Validation

SSO success > 99.5% for 2 hours. No change to NHI-lookup.
