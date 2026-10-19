# Metro Health — Patient Portal SAML runbook

Owner: Apex Managed Services (health roster)
Customer: Metro Health
System: Patient Portal (SAML 2.0 IdP)

## Severity

| Symptom | Severity |
|---------|----------|
| SSO assertion rejected for > 2% of logins | SEV-1 |
| NHI-lookup timeout with SSO healthy | SEV-2 |

## Assertion rejected

If the portal logs `Conditions/NotOnOrAfter failed`, treat as **clock-skew** between portal and IdP. That is **MH-2201**. NTP first, then skew tolerance.

Do not pull banking or payments evidence into this customer. Metro Health has no ISO switch.

## Approved recovery (MH-2201)

1. Confirm chrony/NTP on portal and IdP (offset < 5s).
2. Set portal `SAML_CLOCK_SKEW_SECONDS=120`.
3. Reject assertions that fail `NotOnOrAfter` after skew apply; do not disable signature checks.
4. NHI-lookup stays on the existing API; do not cache assertions to "work around" skew.
