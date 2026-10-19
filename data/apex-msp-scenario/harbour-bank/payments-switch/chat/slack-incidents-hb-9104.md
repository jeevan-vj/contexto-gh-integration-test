# Slack #hb-payments-incidents — HB-9104 war room

**Channel:** #hb-payments-incidents  
**Date:** 2026-08-26

**jordan.lee** 16:12  
Seeing `PEND_ACK` climb on the switch. Alliance Access still 7.1.9 after last week's DR. Logs: `MQRC_MAX_CONNS_LIMIT`. This is the HB-4412 pattern.

**priya.sre** 16:14  
Check `MAX_CHANNELS` on the bridge box. CAB-8821 set it to 80. If DR restored the snapshot we're back on 20.

**harbour.ops** 16:16  
Canary pipeline `eom-settlement #8831` failed the channel-headroom gate. Linking HB-9104.

**jordan.lee** 16:18  
Do not resubmit the batch from the ops portal — HB-PMT-002 duplicate risk until `RETRY_IDEMPOTENCY=true`. Pulling the runbook and vendor 7.2.4 advisory.
