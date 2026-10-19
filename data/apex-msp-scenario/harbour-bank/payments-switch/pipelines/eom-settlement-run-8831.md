# Pipeline eom-settlement #8831 (failed)

**System:** Azure DevOps (Harbour Bank payments)  
**Definition:** `eom-settlement`  
**Run:** 8831  
**Time:** 2026-08-26T03:55:00Z  
**Result:** Failed — channel-headroom gate

## Gate

`alliance_bridge` canary requires `active_channels / MAX_CHANNELS < 0.6` at 2x projected month-end rate.

## Log excerpt

```
[gate] MAX_CHANNELS=20
[gate] projected_inflight=74
[gate] FAIL MQRC_MAX_CONNS_LIMIT class — see HB-PMT-001 / HB-4412
[gate] required: MAX_CHANNELS=80 and AA 7.2.4
```

## Linked

- Incident HB-9104
- Last green run used CAB-8821 values on AA 7.2.4
