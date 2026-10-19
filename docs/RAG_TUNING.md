# RAG Tuning Guide (R5 / R6)

## Profiles (R6)

Set in `.env`:

```bash
RAG_PROFILE=staging   # or production | default
```

| Profile | Hybrid | Rerank | KG | Contextual (C2) | Grade loop (A2) | Diversity (R7) | Recency (R8) |
|---------|--------|--------|-----|-----------------|-----------------|----------------|--------------|
| `default` | env only | env only | env only | env only | env only | env only | env only |
| `staging` | on | on | on | on | on | on | on |
| `production` | on | on | off | on | off | on | on |

Profile overrides apply after env load via `get_settings()` → `apply_rag_profile()`.

Explicit env vars still load first; profile merges recommended flags for staging/production.

## Recommended starting thresholds (R5)

From [`backend/app/config.py`](../backend/app/config.py) defaults — tune using golden eval (R4):

| Setting | Default | Notes |
|---------|---------|-------|
| `rag_top_k` | 8 | Retrieved chunks before rerank trim |
| `rag_score_threshold` | 0.35 | Qdrant score filter; lower = more recall |
| `rag_expansion_score_threshold` | 0.6 | Triggers second query embed+search |
| `rag_expansion_min_chunks` | 2 | Expansion if fewer chunks |
| `rag_rerank_top_k` | 8 | After reranker |
| `rag_chunk_size` / `rag_chunk_overlap` | 900 / 150 | Unified ingest chunking (C1) |
| `rag_contextual_retrieval_enabled` | false | Prepend doc/section context to embed text (C2); raw text in citations |
| `rag_grade_evidence_enabled` | false | Bounded re-retrieve after weak rerank scores (A2); see [`AGENT_MODES.md`](./AGENT_MODES.md) |
| `rag_diversity_caps_enabled` | false | Cap chunks per `source_name` / `source_type` after rerank (R7) |
| `rag_diversity_max_per_source_name` | 2 | Max chunks from one source document/thread |
| `rag_diversity_max_per_source_type` | 4 | Max chunks from one source type (e.g. Slack) |
| `rag_recency_decay_enabled` | false | Source-type half-life score decay after retrieve (R8) |
| `rag_recency_half_lives_json` | `""` | Optional JSON overrides, e.g. `{"slack_message":7}` |

Recency half-life defaults (days): Slack/Teams/resolved chat+incident = 30; GitHub/Jira tickets = 90; documents/code/wiki/SharePoint/etc. = 0 (no decay). See [`CEREBRAS_KB_ALIGNMENT.md`](./CEREBRAS_KB_ALIGNMENT.md) and [`backend/app/agents/ranking.py`](../backend/app/agents/ranking.py).

Decay reorders chunks. It does not stop synthesis from blending two facts about the same incident. That label is separate and always on. See [`SOURCE_CONFLICTS.md`](./SOURCE_CONFLICTS.md).

## Golden eval (R4)

```bash
cd backend
python scripts/run_golden_eval.py --tenant-id 1 --project-id 1
```

Cases: [`backend/data/golden_eval_cases.json`](../backend/data/golden_eval_cases.json) (22 queries).

Target: **mean recall@k ≥ 50%** on ingested ShopMax KB before promoting profile to production.

## Hybrid migration

If enabling hybrid on an existing dense-only collection:

```bash
cd backend
python scripts/migrate_hybrid.py
```

Then set `RAG_PROFILE=staging` and restart API + **celery-worker** (KG tasks run via `app.background.tasks.kg`).

## Latency budget (R2)

With `rag_reranker_enabled=true` (flashrank):

- Expect +100–300ms on retrieval path vs dense-only
- Monitor `node_timings.retrieve` and `node_timings.rerank` in chat `done` SSE
