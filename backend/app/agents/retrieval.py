from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.agents.modes import get_mode_capabilities
from app.agents.ranking import apply_recency_decay, parse_half_lives_json
from app.agents.state import AgentState
from app.config import get_settings
from app.context_graph.models import seed_issue_keys_from_chunks
from app.context_graph.search import search_incident_context
from app.llm import get_embeddings
from app.llm.factory import get_chat_llm_for_request
from app.logging import get_logger
from app.models.db import ChatSession, SessionLocal, Task
from app.security.query_scope import balance_chunks_by_tenant, filter_chunks_to_authorized
from app.vectordb.search import search_chunks

logger = get_logger(__name__)
POLICY_SOURCE_KEYWORDS = ("policy", "compliance", "handbook", "sop", "standard")


def _resolve_search_scope(state: AgentState) -> tuple[list[int], int | None, bool]:
    """Return (tenant_ids, project_id, is_multi_tenant)."""
    searchable = state.get("searchable_tenant_ids") or state.get("authorized_tenant_ids")
    if searchable:
        tenant_ids = [int(t) for t in searchable]
    elif state.get("tenant_id") is not None:
        tenant_ids = [int(state["tenant_id"])]
    else:
        tenant_ids = []
    project_id = state.get("project_id")
    is_multi = state.get("scope_mode") == "all_authorized" or len(tenant_ids) > 1
    # Multi-scope searches are tenant-wide within each authorized tenant.
    if is_multi:
        project_id = None
    return tenant_ids, project_id, is_multi


def _search_for_query(
    *,
    query: str,
    query_vector: list[float],
    sparse_vector,
    tenant_ids: list[int],
    project_id: int | None,
    limit: int,
    is_multi: bool,
) -> list[dict]:
    if not tenant_ids:
        return []
    fetch_limit = limit * max(2, min(len(tenant_ids), 4)) if is_multi else limit
    # Task-scoped conversation memory is pulled only through the dedicated task query
    # (_search_task_conversation_memory), never the general project-wide query (ADR-0007).
    exclude = ["conversation_memory"]
    if len(tenant_ids) == 1:
        chunks = search_chunks(
            query_vector=query_vector,
            tenant_id=tenant_ids[0],
            project_id=project_id,
            sparse_vector=sparse_vector,
            limit=fetch_limit,
            exclude_source_types=exclude,
        )
    else:
        chunks = search_chunks(
            query_vector=query_vector,
            tenant_ids=tenant_ids,
            project_id=None,
            sparse_vector=sparse_vector,
            limit=fetch_limit,
            exclude_source_types=exclude,
        )
    chunks = filter_chunks_to_authorized(chunks, tenant_ids)
    if is_multi:
        chunks = balance_chunks_by_tenant(chunks, limit=limit)
    return chunks[:limit]


def _memory_session_id(chunk: dict, tenant_id: int, project_id: int | None, task_id: int) -> int | None:
    """Match the canonical payload written by chat_ingest and ingestion.common."""
    payload = chunk.get("payload")
    if not isinstance(payload, dict) or payload.get("source_type") != "conversation_memory":
        return None
    meta = payload.get("metadata")
    if not isinstance(meta, dict):
        return None
    session_id = meta.get("session_id")
    if type(session_id) is not int or not 0 < session_id <= 2_147_483_647:
        return None
    if (
        payload.get("tenant_id") != str(tenant_id)
        or payload.get("project_id") != str(project_id or 0)
        or payload.get("task_id") != str(task_id)
        or type(meta.get("task_id")) is not int
        or meta["task_id"] != task_id
        or "project_id" not in meta
        or type(meta["project_id"]) is not type(project_id)
        or meta["project_id"] != project_id
        or payload.get("source_name") != f"conversation_memory_{session_id}"
        or payload.get("source_url") != f"/api/sessions/{session_id}"
    ):
        return None
    return session_id


def _search_task_conversation_memory(
    *,
    query_vector: list[float],
    sparse_vector,
    tenant_id: int,
    project_id: int | None,
    task_id: int,
    limit: int,
) -> list[dict]:
    """Recall prior conversation memory for the active task only (ADR-0007, strict task scope)."""
    chunks = search_chunks(
        query_vector=query_vector,
        tenant_id=tenant_id,
        project_id=project_id,
        sparse_vector=sparse_vector,
        limit=limit,
        source_types=["conversation_memory"],
        task_id=task_id,
    )
    # The index may still describe a session's previous assignment. Check the
    # current task and session together, without limiting team recall to the author.
    candidates = [
        (session_id, chunk)
        for chunk in chunks
        if (session_id := _memory_session_id(chunk, tenant_id, project_id, task_id)) is not None
    ]
    if not candidates:
        return []
    query = (
        select(ChatSession.id)
        .join(Task, Task.id == ChatSession.task_id)
        .where(
            ChatSession.id.in_({session_id for session_id, _ in candidates}),
            ChatSession.scope_mode == "scoped",
            ChatSession.tenant_id == tenant_id,
            ChatSession.project_id == project_id,
            Task.id == task_id,
            Task.tenant_id == tenant_id,
            (Task.project_id == project_id) | Task.project_id.is_(None),
        )
    )
    try:
        with SessionLocal() as db:
            eligible = set(db.scalars(query))
    except SQLAlchemyError:
        logger.warning("task_memory_membership_unavailable", candidate_count=len(candidates))
        return []
    return [chunk for session_id, chunk in candidates if session_id in eligible]


def _expand_query_with_context(message: str, chat_history: list[dict], settings, model_id: str | None = None) -> str:
    """Expand a vague follow-up query using conversation context."""
    if not chat_history:
        return message

    vague_indicators = [
        len(message.split()) < 5,
        any(word in message.lower() for word in ["it", "they", "that", "this", "the data", "more", "list"]),
    ]

    if not any(vague_indicators):
        return message

    recent_history = chat_history[-4:]
    history_text = "\n".join([
        f"{'User' if m.get('role') == 'user' else 'Assistant'}: {m.get('content', '')[:300]}"
        for m in recent_history
    ])

    llm = get_chat_llm_for_request(model_id, settings, temperature=0)
    expansion_prompt = f"""Given this conversation history and a follow-up question, rewrite the question to be self-contained and specific for a knowledge base search.

CONVERSATION HISTORY:
{history_text}

FOLLOW-UP QUESTION: {message}

Rewrite the question to include the specific topic/subject from the conversation. Keep it concise (under 50 words).
Return ONLY the rewritten question, nothing else."""

    try:
        response = llm.invoke(expansion_prompt)
        expanded = response.content.strip() if hasattr(response, 'content') else str(response).strip()
        logger.info("query_expanded", original=message, expanded=expanded[:100])
        return expanded
    except Exception as e:
        logger.warning("query_expansion_failed", error=str(e))
        return message


def _context_graph_is_richer(incoming: dict, kept: dict) -> bool:
    """True when incoming carries approved graph facts the kept copy lacks."""
    graph = incoming.get("context_graph")
    if not isinstance(graph, dict):
        return False
    kept_graph = kept.get("context_graph")
    if not isinstance(kept_graph, dict):
        return True

    def _has_facts(item: dict) -> bool:
        return bool(item.get("root_causes") or item.get("actions") or item.get("verification"))

    return _has_facts(graph) and not _has_facts(kept_graph)


def _copy_context_graph(kept: dict, incoming: dict) -> dict:
    if not _context_graph_is_richer(incoming, kept):
        return kept
    return {**kept, "context_graph": incoming["context_graph"]}


def _merge_and_dedupe_chunks(chunks_list: list[list[dict]]) -> list[dict]:
    """Merge multiple chunk lists and dedupe by chunk id, keeping highest score."""
    seen: dict[str, dict] = {}
    for chunks in chunks_list:
        for chunk in chunks:
            chunk_id = chunk["id"]
            current = seen.get(chunk_id)
            if current is None:
                seen[chunk_id] = chunk
            elif chunk["score"] > current["score"]:
                seen[chunk_id] = _copy_context_graph(chunk, current)
            else:
                seen[chunk_id] = _copy_context_graph(current, chunk)
    return sorted(seen.values(), key=lambda c: c["score"], reverse=True)


def _rrf_merge(chunks_list: list[list[dict]], k: int = 60) -> list[dict]:
    """Reciprocal Rank Fusion: merge rankings with RRF score = sum(1/(k+rank))."""
    scores: dict[str, float] = {}
    for chunks in chunks_list:
        for rank, chunk in enumerate(chunks, start=1):
            cid = chunk["id"]
            scores[cid] = scores.get(cid, 0) + 1 / (k + rank)

    seen: dict[str, dict] = {}
    for chunks in chunks_list:
        for chunk in chunks:
            cid = chunk["id"]
            scored = {**chunk, "score": scores.get(cid, 0)}
            current = seen.get(cid)
            if current is None:
                seen[cid] = scored
            else:
                seen[cid] = _copy_context_graph({**current, "score": scored["score"]}, scored)
    return sorted(seen.values(), key=lambda c: c["score"], reverse=True)


def _needs_expansion(chunks: list[dict], settings) -> bool:
    """Quality gate: decide whether initial retrieval is strong enough or needs expansion."""
    if len(chunks) < settings.rag_expansion_min_chunks:
        return True
    if chunks and chunks[0]["score"] < settings.rag_expansion_score_threshold:
        return True
    return False


def _filter_policy_chunks(chunks: list[dict]) -> list[dict]:
    filtered: list[dict] = []
    for chunk in chunks:
        payload = chunk.get("payload", {})
        source_name = str(payload.get("source_name", "")).lower()
        source_type = str(payload.get("source_type", "")).lower()
        if any(keyword in source_name for keyword in POLICY_SOURCE_KEYWORDS):
            filtered.append(chunk)
            continue
        if source_type in {"confluence_page", "jira_issue"} and any(
            keyword in str(payload.get("chunk_text", "")).lower() for keyword in ("policy", "must", "shall", "required")
        ):
            filtered.append(chunk)
    return filtered


def _make_sparse_query_vector(query: str, settings):
    """Generate sparse query vector when hybrid search is enabled, or return None."""
    if not settings.rag_hybrid_search_enabled:
        return None
    from app.vectordb.sparse import embed_sparse_query  # noqa: PLC0415
    return embed_sparse_query(query)


# Approved incident memory stays authoritative. Automatic conversation memory gets a
# strictly smaller boost than the minimum resolved_incident boost, so a curated resolution
# always outranks an equally similar raw conversation (ADR-0007).
_RESOLVED_INCIDENT_MIN_BOOST = 0.25
_CONVERSATION_MEMORY_BOOST = 0.1


def _boost_resolved_incident_chunks(chunks: list[dict], query: str) -> list[dict]:
    """Prioritize prior incident memories when query likely references repeated incidents."""
    query_lower = query.lower()
    boosted: list[dict] = []
    for chunk in chunks:
        payload = chunk.get("payload", {})
        source_type = str(payload.get("source_type") or "")
        score = float(chunk.get("score") or 0.0)
        if source_type == "resolved_incident":
            score += _RESOLVED_INCIDENT_MIN_BOOST
            metadata = payload.get("metadata", {})
            issue_key = str(metadata.get("issue_key") or "").strip()
            if issue_key and issue_key.lower() in query_lower:
                score += 0.25
            chunk_text = str(payload.get("chunk_text") or "").lower()
            if chunk_text and any(token in chunk_text for token in query_lower.split()[:8]):
                score += 0.1
        elif source_type == "conversation_memory":
            score += _CONVERSATION_MEMORY_BOOST
        boosted.append({**chunk, "score": score})
    return sorted(boosted, key=lambda c: c["score"], reverse=True)


def retrieval_node(state: AgentState) -> AgentState:
    settings = get_settings()
    capabilities = get_mode_capabilities(state, settings)
    chat_history = state.get("chat_history", [])
    hybrid = settings.rag_hybrid_search_enabled
    retrieve_pass = state.get("retrieve_pass", 0) + 1
    state["retrieve_pass"] = retrieve_pass
    force_expansion = bool(state.get("force_query_expansion"))
    tenant_ids, project_id, is_multi = _resolve_search_scope(state)

    logger.info(
        "retrieval_started",
        tenant_id=state.get("tenant_id"),
        tenant_ids=tenant_ids,
        project_id=project_id,
        scope_mode=state.get("scope_mode", "scoped"),
        history_length=len(chat_history),
        hybrid=hybrid,
        retrieve_pass=retrieve_pass,
        force_expansion=force_expansion,
    )

    if not tenant_ids:
        state["retrieved_chunks"] = []
        state["insufficient_evidence"] = True
        state["hybrid_search_used"] = hybrid
        state["recency_decay_used"] = False
        state["context_graph_used"] = False
        state["context_graph_result_count"] = 0
        state["context_graph_latency_ms"] = 0
        state["context_graph_degraded"] = False
        logger.warning("retrieval_aborted_empty_tenant_scope")
        return state

    original_query = state["message"]
    rewritten_query = state.get("rewritten_query")
    retrieval_query = rewritten_query.strip() if isinstance(rewritten_query, str) and rewritten_query.strip() else original_query
    sub_queries = state.get("sub_queries")
    search_queries = sub_queries if sub_queries else [retrieval_query]
    embeddings = get_embeddings(settings)

    retrieval_limit = settings.rag_top_k
    if settings.rag_reranker_enabled:
        retrieval_limit = settings.rag_rerank_top_k * settings.rag_rerank_candidate_multiplier

    all_chunk_lists: list[list[dict]] = []
    for query in search_queries:
        query_vector = embeddings.embed_query(query)
        sparse_vector = _make_sparse_query_vector(query, settings)
        all_chunk_lists.append(
            _search_for_query(
                query=query,
                query_vector=query_vector,
                sparse_vector=sparse_vector,
                tenant_ids=tenant_ids,
                project_id=project_id,
                limit=retrieval_limit,
                is_multi=is_multi,
            )
        )

    original_vector = embeddings.embed_query(retrieval_query)
    original_sparse = _make_sparse_query_vector(retrieval_query, settings)
    if sub_queries and retrieval_query not in sub_queries:
        original_chunks = _search_for_query(
            query=retrieval_query,
            query_vector=original_vector,
            sparse_vector=original_sparse,
            tenant_ids=tenant_ids,
            project_id=project_id,
            limit=retrieval_limit,
            is_multi=is_multi,
        )
        all_chunk_lists.append(original_chunks)

    # Strict task-scoped recall of prior conversation memory (ADR-0007). Single tenant/project only.
    task_id = state.get("task_id")
    if task_id is not None and not is_multi and len(tenant_ids) == 1:
        task_memory = _search_task_conversation_memory(
            query_vector=original_vector,
            sparse_vector=original_sparse,
            tenant_id=tenant_ids[0],
            project_id=project_id,
            task_id=int(task_id),
            limit=retrieval_limit,
        )
        if task_memory:
            all_chunk_lists.append(task_memory)

    primary_chunks = _merge_and_dedupe_chunks(all_chunk_lists) if all_chunk_lists else []
    expansion_used = False

    if force_expansion or _needs_expansion(primary_chunks, settings):
        expanded_query = _expand_query_with_context(retrieval_query, chat_history, settings, state.get("model_id"))
        if expanded_query != retrieval_query:
            expanded_vector = embeddings.embed_query(expanded_query)
            expanded_sparse = _make_sparse_query_vector(expanded_query, settings)
            expanded_chunks = _search_for_query(
                query=expanded_query,
                query_vector=expanded_vector,
                sparse_vector=expanded_sparse,
                tenant_ids=tenant_ids,
                project_id=project_id,
                limit=retrieval_limit,
                is_multi=is_multi,
            )
            all_chunk_lists.append(expanded_chunks)
            expansion_used = True

    if settings.rag_kg_enabled:
        try:
            from app.kg.search import search_chunks_via_graph  # noqa: PLC0415

            if is_multi:
                kg_lists: list[list[dict]] = []
                for tid in tenant_ids:
                    kg_lists.append(
                        search_chunks_via_graph(
                            query=retrieval_query,
                            tenant_id=tid,
                            project_id=None,
                            limit=retrieval_limit,
                            settings=settings,
                        )
                    )
                kg_chunks = filter_chunks_to_authorized(
                    _merge_and_dedupe_chunks(kg_lists),
                    tenant_ids,
                )
                if kg_chunks:
                    all_chunk_lists.append(balance_chunks_by_tenant(kg_chunks, limit=retrieval_limit))
            else:
                kg_chunks = search_chunks_via_graph(
                    query=retrieval_query,
                    tenant_id=tenant_ids[0],
                    project_id=project_id,
                    limit=retrieval_limit,
                    settings=settings,
                )
                if kg_chunks:
                    all_chunk_lists.append(filter_chunks_to_authorized(kg_chunks, tenant_ids))
        except Exception as e:
            logger.warning("kg_search_failed", error=str(e))

    context_graph_used = False
    context_graph_result_count = 0
    context_graph_latency_ms = 0
    context_graph_degraded = False
    if getattr(settings, "rag_context_graph_enabled", False) is True and tenant_ids:
        try:
            seed_chunk_ids = [str(chunk.get("id")) for chunk in primary_chunks if chunk.get("id")]
            seed_issue_keys = seed_issue_keys_from_chunks(primary_chunks)
            graph_lists: list[list[dict]] = []
            scoped_project = None if is_multi else project_id
            for tid in tenant_ids:
                graph_chunks, graph_metrics = search_incident_context(
                    query=retrieval_query,
                    tenant_id=tid,
                    project_id=scoped_project,
                    seed_chunk_ids=seed_chunk_ids,
                    seed_issue_keys=seed_issue_keys,
                    limit=retrieval_limit,
                    settings=settings,
                )
                context_graph_latency_ms += int(graph_metrics.get("latency_ms") or 0)
                context_graph_degraded = context_graph_degraded or bool(graph_metrics.get("degraded"))
                if graph_chunks:
                    graph_lists.append(graph_chunks)
                    context_graph_used = True
                    context_graph_result_count += len(graph_chunks)
            if graph_lists:
                merged_graph = filter_chunks_to_authorized(
                    _merge_and_dedupe_chunks(graph_lists),
                    tenant_ids,
                )
                if is_multi:
                    merged_graph = balance_chunks_by_tenant(merged_graph, limit=retrieval_limit)
                if merged_graph:
                    all_chunk_lists.append(merged_graph)
        except Exception as e:
            context_graph_degraded = True
            logger.warning("context_graph_search_failed", error=str(e))

    if len(all_chunk_lists) > 1:
        merged_chunks = _rrf_merge(all_chunk_lists)[:retrieval_limit]
    else:
        merged_chunks = _merge_and_dedupe_chunks(all_chunk_lists)[:retrieval_limit]
    final_chunks = filter_chunks_to_authorized(merged_chunks, tenant_ids)
    if is_multi:
        final_chunks = balance_chunks_by_tenant(final_chunks, limit=retrieval_limit)
    if capabilities["strict_policy"]:
        final_chunks = _filter_policy_chunks(final_chunks)
    final_chunks = _boost_resolved_incident_chunks(final_chunks, retrieval_query)

    # Strict `is True` so MagicMock settings in tests do not auto-enable.
    recency_enabled = getattr(settings, "rag_recency_decay_enabled", False) is True
    if recency_enabled:
        final_chunks = apply_recency_decay(
            final_chunks,
            half_lives=parse_half_lives_json(getattr(settings, "rag_recency_half_lives_json", "") or ""),
            enabled=True,
        )
    state["recency_decay_used"] = recency_enabled and len(final_chunks) > 0

    state["retrieved_chunks"] = final_chunks
    state["insufficient_evidence"] = len(final_chunks) == 0
    state["hybrid_search_used"] = hybrid
    state["context_graph_used"] = context_graph_used
    state["context_graph_result_count"] = context_graph_result_count
    state["context_graph_latency_ms"] = context_graph_latency_ms
    state["context_graph_degraded"] = context_graph_degraded

    top_score = final_chunks[0]["score"] if final_chunks else None
    logger.info(
        "retrieval_complete",
        chunk_count=len(final_chunks),
        top_score=top_score,
        insufficient_evidence=state["insufficient_evidence"],
        search_query=retrieval_query[:50],
        rewritten_query_used=retrieval_query != original_query,
        expansion_used=expansion_used,
        hybrid=hybrid,
        recency_decay_used=state["recency_decay_used"],
        context_graph_used=context_graph_used,
        context_graph_result_count=context_graph_result_count,
        context_graph_degraded=context_graph_degraded,
        scope_mode=state.get("scope_mode", "scoped"),
    )
    return state
