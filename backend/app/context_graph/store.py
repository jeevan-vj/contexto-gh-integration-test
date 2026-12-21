"""Context-graph store protocol with in-memory and Neo4j implementations."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any, Protocol

from neo4j import Query

from app.config import get_settings
from app.context_graph.models import ALLOWED_REL_TYPES, GraphEdge, GraphHit, GraphNode
from app.context_graph.schema import (
    CLEAR_CONTEXTO,
    CLOSE_OPEN_FACTS,
    CLOSE_SOURCE_FACTS,
    COUNT_NODES,
    GET_NODE,
    HEALTH_QUERY,
    MATCH_ISSUE_KEYS,
    MERGE_EDGE,
    MERGE_NODE_NO_APOC,
    SCHEMA_STATEMENTS,
    SET_LABEL_STATEMENTS,
    project_visible,
    traverse_evidence_cypher,
)
from app.logging import get_logger

logger = get_logger(__name__)


def _now() -> datetime:
    return datetime.now(UTC)


def _iso(value: datetime | str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.isoformat()
    return str(value)


def _parse_dt(value: datetime | str | None) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=UTC)
    text = str(value).replace("Z", "+00:00")
    parsed = datetime.fromisoformat(text)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _keep_earlier_valid_from(existing: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    merged = dict(existing)
    old_from = _parse_dt(merged.get("valid_from"))
    new_from = _parse_dt(incoming.get("valid_from"))
    merged.update(incoming)
    if old_from and (new_from is None or old_from < new_from):
        merged["valid_from"] = _iso(old_from)
    return merged


def _hit_rank(hit: GraphHit) -> tuple:
    resolved = "RESOLVED_BY" in hit.path_rel_types
    approved = hit.authority == "human_approved"
    return (not hit.current, not resolved, not approved, hit.hops, hit.chunk_id)


def _ordered_titles(raw: Any) -> tuple[str, ...]:
    ranked: list[tuple[int, str]] = []
    for item in raw or []:
        if isinstance(item, dict):
            title = str(item.get("title") or "").strip()
            ordinal = item.get("ordinal")
        else:
            title = str(item or "").strip()
            ordinal = 0
        if not title:
            continue
        ranked.append((int(ordinal) if isinstance(ordinal, int) else 0, title))
    ranked.sort(key=lambda pair: (pair[0], pair[1]))
    seen: list[str] = []
    for _ordinal, title in ranked:
        if title not in seen:
            seen.append(title)
    return tuple(seen)


def _in_window(props: dict[str, Any], as_of: datetime) -> bool:
    valid_from = _parse_dt(props.get("valid_from")) or datetime.min.replace(tzinfo=UTC)
    valid_to = _parse_dt(props.get("valid_to"))
    if valid_from > as_of:
        return False
    if valid_to is not None and valid_to <= as_of:
        return False
    return True


class ContextGraphStore(Protocol):
    def initialize_schema(self) -> None: ...
    def health(self) -> dict[str, Any]: ...
    def merge_node(self, node: GraphNode) -> None: ...
    def merge_edge(self, edge: GraphEdge) -> None: ...
    def close_open_facts(self, *, parent_id: str, fact_type: str, closed_at: datetime) -> int: ...
    def close_source_facts(
        self,
        *,
        tenant_id: int,
        project_id: int,
        source_name: str,
        source_type: str | None = None,
        closed_at: datetime | None = None,
    ) -> int: ...
    def get_node(self, node_id: str) -> GraphNode | None: ...
    def count_nodes(self, *, label: str | None = None, tenant_id: int | None = None) -> int: ...
    def traverse_evidence(
        self,
        *,
        tenant_id: int,
        project_id: int | None,
        seed_node_ids: list[str] | None = None,
        seed_issue_keys: list[str] | None = None,
        seed_chunk_ids: list[str] | None = None,
        as_of: datetime | None = None,
        max_hops: int = 3,
        limit: int = 8,
        allowed_project_ids: list[int] | None = None,
    ) -> list[GraphHit]: ...
    def match_issue_keys(
        self,
        *,
        tenant_id: int,
        project_id: int | None,
        tokens: list[str],
        as_of: datetime | None = None,
        min_hits: int = 2,
        limit: int = 3,
        allowed_project_ids: list[int] | None = None,
    ) -> list[str]: ...
    def clear_contexto_nodes(self, *, tenant_id: int | None = None) -> int: ...


class NullContextGraphStore:
    """No-op store used when the context graph is disabled or unreachable."""

    def initialize_schema(self) -> None:
        return None

    def health(self) -> dict[str, Any]:
        return {"ok": True, "enabled": False, "backend": "null"}

    def merge_node(self, node: GraphNode) -> None:
        return None

    def merge_edge(self, edge: GraphEdge) -> None:
        return None

    def close_open_facts(self, *, parent_id: str, fact_type: str, closed_at: datetime) -> int:
        return 0

    def close_source_facts(
        self,
        *,
        tenant_id: int,
        project_id: int,
        source_name: str,
        source_type: str | None = None,
        closed_at: datetime | None = None,
    ) -> int:
        return 0

    def get_node(self, node_id: str) -> GraphNode | None:
        return None

    def count_nodes(self, *, label: str | None = None, tenant_id: int | None = None) -> int:
        return 0

    def traverse_evidence(
        self,
        *,
        tenant_id: int,
        project_id: int | None,
        seed_node_ids: list[str] | None = None,
        seed_issue_keys: list[str] | None = None,
        seed_chunk_ids: list[str] | None = None,
        as_of: datetime | None = None,
        max_hops: int = 3,
        limit: int = 8,
        allowed_project_ids: list[int] | None = None,
    ) -> list[GraphHit]:
        return []

    def match_issue_keys(
        self,
        *,
        tenant_id: int,
        project_id: int | None,
        tokens: list[str],
        as_of: datetime | None = None,
        min_hits: int = 2,
        limit: int = 3,
        allowed_project_ids: list[int] | None = None,
    ) -> list[str]:
        return []

    def clear_contexto_nodes(self, *, tenant_id: int | None = None) -> int:
        return 0


class InMemoryContextGraphStore:
    """Deterministic store for unit tests and fail-closed local runs."""

    def __init__(self) -> None:
        self.nodes: dict[str, GraphNode] = {}
        self.edges: list[GraphEdge] = []
        self._schema_ready = False

    def initialize_schema(self) -> None:
        self._schema_ready = True

    def health(self) -> dict[str, Any]:
        return {
            "ok": True,
            "enabled": True,
            "backend": "memory",
            "schema_ready": self._schema_ready,
            "node_count": len(self.nodes),
        }

    def merge_node(self, node: GraphNode) -> None:
        props = dict(node.properties)
        existing = self.nodes.get(node.node_id)
        if existing:
            merged = _keep_earlier_valid_from(existing.properties, props)
            labels = tuple(dict.fromkeys((*existing.labels, *node.labels, "ContextNode")))
            self.nodes[node.node_id] = GraphNode(node.node_id, labels, merged)
            return
        labels = tuple(dict.fromkeys((*node.labels, "ContextNode")))
        self.nodes[node.node_id] = GraphNode(node.node_id, labels, props)

    def merge_edge(self, edge: GraphEdge) -> None:
        if edge.rel_type not in ALLOWED_REL_TYPES:
            raise ValueError(f"unsupported relationship type: {edge.rel_type}")
        for existing in self.edges:
            if (
                existing.source_id == edge.source_id
                and existing.target_id == edge.target_id
                and existing.rel_type == edge.rel_type
            ):
                merged = _keep_earlier_valid_from(existing.properties, edge.properties)
                existing.properties.clear()
                existing.properties.update(merged)
                return
        self.edges.append(
            GraphEdge(edge.source_id, edge.target_id, edge.rel_type, dict(edge.properties))
        )

    def close_open_facts(self, *, parent_id: str, fact_type: str, closed_at: datetime) -> int:
        closed = 0
        closed_iso = _iso(closed_at)
        fact_ids = {
            edge.target_id
            for edge in self.edges
            if edge.source_id == parent_id and edge.rel_type == "HAS_FACT"
        }
        for node_id in fact_ids:
            node = self.nodes.get(node_id)
            if node is None:
                continue
            if node.properties.get("fact_type") != fact_type:
                continue
            if node.properties.get("valid_to") is not None:
                continue
            node.properties["valid_to"] = closed_iso
            closed += 1
        return closed

    def close_source_facts(
        self,
        *,
        tenant_id: int,
        project_id: int,
        source_name: str,
        source_type: str | None = None,
        closed_at: datetime | None = None,
    ) -> int:
        closed_iso = _iso(closed_at or _now())
        closed = 0
        matched_ids: set[str] = set()
        for node in self.nodes.values():
            props = node.properties
            if int(props.get("tenant_id", -1)) != tenant_id:
                continue
            if int(props.get("project_id", -1)) != project_id:
                continue
            if props.get("source_name") != source_name:
                continue
            if source_type and props.get("source_type") != source_type:
                continue
            matched_ids.add(node.node_id)
            if props.get("valid_to") is None:
                props["valid_to"] = closed_iso
                closed += 1
        for edge in self.edges:
            if edge.source_id not in matched_ids and edge.target_id not in matched_ids:
                continue
            if int(edge.properties.get("tenant_id", tenant_id)) != tenant_id:
                continue
            if edge.properties.get("valid_to") is None:
                edge.properties["valid_to"] = closed_iso
        return closed

    def get_node(self, node_id: str) -> GraphNode | None:
        return self.nodes.get(node_id)

    def count_nodes(self, *, label: str | None = None, tenant_id: int | None = None) -> int:
        count = 0
        for node in self.nodes.values():
            if label and label not in node.labels:
                continue
            if tenant_id is not None and int(node.properties.get("tenant_id", -1)) != tenant_id:
                continue
            count += 1
        return count

    def traverse_evidence(
        self,
        *,
        tenant_id: int,
        project_id: int | None,
        seed_node_ids: list[str] | None = None,
        seed_issue_keys: list[str] | None = None,
        seed_chunk_ids: list[str] | None = None,
        as_of: datetime | None = None,
        max_hops: int = 3,
        limit: int = 8,
        allowed_project_ids: list[int] | None = None,
    ) -> list[GraphHit]:
        as_of = as_of or _now()
        hop_cap = max(1, min(int(max_hops), 5))
        seed_ids = set(seed_node_ids or [])
        issue_keys = set(seed_issue_keys or [])
        chunk_ids = set(seed_chunk_ids or [])
        outgoing: dict[tuple[str, str], list[GraphEdge]] = defaultdict(list)
        incoming: dict[tuple[str, str], list[GraphEdge]] = defaultdict(list)
        for edge in self.edges:
            if edge.rel_type not in ALLOWED_REL_TYPES:
                continue
            outgoing[(edge.source_id, edge.rel_type)].append(edge)
            incoming[(edge.target_id, edge.rel_type)].append(edge)

        def node_open(node: GraphNode | None) -> bool:
            if node is None:
                return False
            props = node.properties
            if int(props.get("tenant_id", -1)) != tenant_id:
                return False
            if not project_visible(
                props.get("project_id"),
                project_id=project_id,
                allowed_project_ids=allowed_project_ids,
            ):
                return False
            return _in_window(props, as_of)

        def edge_open(edge: GraphEdge) -> bool:
            if int(edge.properties.get("tenant_id", -1)) != tenant_id:
                return False
            if not project_visible(
                edge.properties.get("project_id"),
                project_id=project_id,
                allowed_project_ids=allowed_project_ids,
            ):
                return False
            return _in_window(edge.properties, as_of)

        def incidents_from_parent(parent: GraphNode) -> list[GraphNode]:
            labels = set(parent.labels)
            if "Incident" in labels:
                return [parent]
            found: list[GraphNode] = []
            if "IncidentResolution" in labels:
                for edge in incoming.get((parent.node_id, "RESOLVED_BY"), []):
                    incident = self.nodes.get(edge.source_id)
                    if edge_open(edge) and node_open(incident) and incident and "Incident" in incident.labels:
                        found.append(incident)
            if "PullRequest" in labels:
                for edge in outgoing.get((parent.node_id, "DERIVED_FROM"), []):
                    incident = self.nodes.get(edge.target_id)
                    if edge_open(edge) and node_open(incident) and incident and "Incident" in incident.labels:
                        found.append(incident)
            return found

        seeds: dict[str, GraphNode] = {}

        def add_incident(node: GraphNode | None) -> None:
            if node is not None and node_open(node) and "Incident" in node.labels:
                seeds[node.node_id] = node

        for node in self.nodes.values():
            if not node_open(node):
                continue
            labels = set(node.labels)
            if "Incident" in labels and (node.node_id in seed_ids or str(node.properties.get("issue_key") or "") in issue_keys):
                add_incident(node)
            if "EvidenceChunk" in labels and (str(node.properties.get("chunk_id") or "") in chunk_ids or node.node_id in seed_ids):
                for edge in incoming.get((node.node_id, "SUPPORTED_BY"), []):
                    if not edge_open(edge):
                        continue
                    parent = self.nodes.get(edge.source_id)
                    if parent is not None and node_open(parent):
                        for incident in incidents_from_parent(parent):
                            add_incident(incident)
            if node.node_id in seed_ids and ("IncidentResolution" in labels or "PullRequest" in labels):
                for incident in incidents_from_parent(node):
                    add_incident(incident)

        hits: dict[str, GraphHit] = {}

        def consider(hit: GraphHit) -> None:
            if hit.hops > hop_cap:
                return
            current = hits.get(hit.chunk_id)
            if current is None or _hit_rank(hit) < _hit_rank(current):
                hits[hit.chunk_id] = hit

        def chunk_hit(chunk: GraphNode, hops: int, path: tuple[str, ...], **facts: Any) -> None:
            chunk_id = str(chunk.properties.get("chunk_id") or "")
            if not chunk_id:
                return
            consider(
                GraphHit(
                    chunk_id=chunk_id,
                    hops=hops,
                    authority=str(chunk.properties.get("authority") or "connector"),
                    current=chunk.properties.get("valid_to") is None,
                    path_rel_types=path,
                    root_causes=facts.get("root_causes") or (),
                    actions=facts.get("actions") or (),
                    verification=facts.get("verification"),
                )
            )

        for incident in seeds.values():
            for edge in outgoing.get((incident.node_id, "SUPPORTED_BY"), []):
                chunk = self.nodes.get(edge.target_id)
                if edge_open(edge) and node_open(chunk) and chunk is not None and "EvidenceChunk" in chunk.labels:
                    chunk_hit(chunk, 1, ("SUPPORTED_BY",))
            if hop_cap < 2:
                continue
            for resolved in outgoing.get((incident.node_id, "RESOLVED_BY"), []):
                resolution = self.nodes.get(resolved.target_id)
                if not (
                    edge_open(resolved)
                    and node_open(resolution)
                    and resolution is not None
                    and "IncidentResolution" in resolution.labels
                ):
                    continue
                causes = _ordered_titles(
                    [
                        {
                            "title": (fact.properties.get("title") if fact else ""),
                            "ordinal": fact.properties.get("ordinal") if fact else 0,
                        }
                        for edge in outgoing.get((resolution.node_id, "HAS_ROOT_CAUSE"), [])
                        if edge_open(edge)
                        for fact in [self.nodes.get(edge.target_id)]
                        if node_open(fact)
                    ]
                )
                actions = _ordered_titles(
                    [
                        {
                            "title": (fact.properties.get("title") if fact else ""),
                            "ordinal": fact.properties.get("ordinal") if fact else 0,
                        }
                        for edge in outgoing.get((resolution.node_id, "HAS_ACTION"), [])
                        if edge_open(edge)
                        for fact in [self.nodes.get(edge.target_id)]
                        if node_open(fact)
                    ]
                )
                verification = None
                for edge in outgoing.get((resolution.node_id, "VERIFIED_BY"), []):
                    fact = self.nodes.get(edge.target_id)
                    if not (edge_open(edge) and node_open(fact) and fact is not None):
                        continue
                    summary = str(fact.properties.get("summary") or "").strip()
                    if summary:
                        verification = summary
                        break
                for edge in outgoing.get((resolution.node_id, "SUPPORTED_BY"), []):
                    chunk = self.nodes.get(edge.target_id)
                    if edge_open(edge) and node_open(chunk) and chunk is not None and "EvidenceChunk" in chunk.labels:
                        chunk_hit(
                            chunk,
                            2,
                            ("RESOLVED_BY", "SUPPORTED_BY"),
                            root_causes=causes,
                            actions=actions,
                            verification=verification,
                        )

        return sorted(hits.values(), key=_hit_rank)[:limit]

    def match_issue_keys(
        self,
        *,
        tenant_id: int,
        project_id: int | None,
        tokens: list[str],
        as_of: datetime | None = None,
        min_hits: int = 2,
        limit: int = 3,
        allowed_project_ids: list[int] | None = None,
    ) -> list[str]:
        if len(tokens) < min_hits:
            return []
        as_of = as_of or _now()
        scored: list[tuple[int, str]] = []
        for node in self.nodes.values():
            if "Incident" not in node.labels:
                continue
            props = node.properties
            if int(props.get("tenant_id", -1)) != tenant_id:
                continue
            if not project_visible(
                props.get("project_id"),
                project_id=project_id,
                allowed_project_ids=allowed_project_ids,
            ):
                continue
            if not _in_window(props, as_of):
                continue
            haystack = " ".join(
                [
                    str(props.get("search_text") or ""),
                    str(props.get("issue_key") or ""),
                    str(props.get("source_name") or ""),
                ]
            ).lower()
            hit_count = sum(1 for token in tokens if token in haystack)
            issue_key = str(props.get("issue_key") or "")
            if hit_count >= min_hits and issue_key:
                scored.append((hit_count, issue_key))
        scored.sort(key=lambda item: (-item[0], item[1]))
        seen: list[str] = []
        for _hits, issue_key in scored:
            if issue_key not in seen:
                seen.append(issue_key)
            if len(seen) >= limit:
                break
        return seen

    def clear_contexto_nodes(self, *, tenant_id: int | None = None) -> int:
        if tenant_id is None:
            deleted = len(self.nodes)
            self.nodes.clear()
            self.edges.clear()
            return deleted
        keep = {
            node_id: node
            for node_id, node in self.nodes.items()
            if int(node.properties.get("tenant_id", -1)) != tenant_id
        }
        deleted = len(self.nodes) - len(keep)
        self.nodes = keep
        self.edges = [
            edge
            for edge in self.edges
            if edge.source_id in keep and edge.target_id in keep
        ]
        return deleted


class Neo4jContextGraphStore:
    def __init__(self, driver: Any | None = None, database: str | None = None) -> None:
        from app.context_graph.client import get_neo4j_driver  # noqa: PLC0415

        settings = get_settings()
        self._driver = driver or get_neo4j_driver()
        self._database = database or settings.neo4j_database
        self._timeout = settings.context_graph_query_timeout_seconds

    def _run(self, cypher: str, **params: Any) -> list[dict[str, Any]]:
        with self._driver.session(database=self._database) as session:
            result = session.run(Query(cypher, timeout=self._timeout), **params)
            return [record.data() for record in result]

    def initialize_schema(self) -> None:
        for statement in SCHEMA_STATEMENTS:
            self._run(statement)

    def health(self) -> dict[str, Any]:
        rows = self._run(HEALTH_QUERY)
        return {
            "ok": bool(rows and rows[0].get("ok") == 1),
            "enabled": True,
            "backend": "neo4j",
            "schema_ready": True,
        }

    def merge_node(self, node: GraphNode) -> None:
        props = dict(node.properties)
        props["node_id"] = node.node_id
        existing = self.get_node(node.node_id)
        if existing:
            old_from = _parse_dt(existing.properties.get("valid_from"))
            new_from = _parse_dt(props.get("valid_from"))
            if old_from and (new_from is None or old_from < new_from):
                props["valid_from"] = _iso(old_from)
        self._run(MERGE_NODE_NO_APOC, node_id=node.node_id, props=props)
        for label in node.labels:
            statement = SET_LABEL_STATEMENTS.get(label)
            if statement:
                self._run(statement, node_id=node.node_id)

    def merge_edge(self, edge: GraphEdge) -> None:
        if edge.rel_type not in ALLOWED_REL_TYPES:
            raise ValueError(f"unsupported relationship type: {edge.rel_type}")
        self._run(
            MERGE_EDGE % edge.rel_type,
            source_id=edge.source_id,
            target_id=edge.target_id,
            props=dict(edge.properties),
            valid_from=edge.properties.get("valid_from"),
        )

    def close_open_facts(self, *, parent_id: str, fact_type: str, closed_at: datetime) -> int:
        rows = self._run(
            CLOSE_OPEN_FACTS,
            parent_id=parent_id,
            fact_type=fact_type,
            closed_at=_iso(closed_at),
        )
        return int(rows[0]["closed"]) if rows else 0

    def close_source_facts(
        self,
        *,
        tenant_id: int,
        project_id: int,
        source_name: str,
        source_type: str | None = None,
        closed_at: datetime | None = None,
    ) -> int:
        rows = self._run(
            CLOSE_SOURCE_FACTS,
            tenant_id=tenant_id,
            project_id=project_id,
            source_name=source_name,
            source_type=source_type,
            closed_at=_iso(closed_at or _now()),
        )
        return int(rows[0]["closed"]) if rows else 0

    def get_node(self, node_id: str) -> GraphNode | None:
        rows = self._run(GET_NODE, node_id=node_id)
        if not rows:
            return None
        raw = rows[0]["n"]
        labels = tuple(label for label in raw.labels) if hasattr(raw, "labels") else ("ContextNode",)
        props = dict(raw) if not isinstance(raw, dict) else dict(raw)
        return GraphNode(node_id=props.get("node_id", node_id), labels=labels, properties=props)

    def count_nodes(self, *, label: str | None = None, tenant_id: int | None = None) -> int:
        rows = self._run(COUNT_NODES, label=label, tenant_id=tenant_id)
        return int(rows[0]["count"]) if rows else 0

    def traverse_evidence(
        self,
        *,
        tenant_id: int,
        project_id: int | None,
        seed_node_ids: list[str] | None = None,
        seed_issue_keys: list[str] | None = None,
        seed_chunk_ids: list[str] | None = None,
        as_of: datetime | None = None,
        max_hops: int = 3,
        limit: int = 8,
        allowed_project_ids: list[int] | None = None,
    ) -> list[GraphHit]:
        as_of = as_of or _now()
        hop_cap = max(1, min(int(max_hops), 5))
        rows = self._run(
            traverse_evidence_cypher(hop_cap),
            tenant_id=tenant_id,
            project_id=project_id,
            allowed_project_ids=allowed_project_ids,
            seed_node_ids=seed_node_ids or [],
            issue_keys=seed_issue_keys or [],
            chunk_ids=seed_chunk_ids or [],
            as_of=_iso(as_of),
        )
        best: dict[str, GraphHit] = {}
        for row in rows:
            chunk_id = row.get("chunk_id")
            if not chunk_id:
                continue
            verification = row.get("verification")
            verification_text = str(verification).strip() if verification else None
            hit = GraphHit(
                chunk_id=str(chunk_id),
                hops=int(row.get("hops") or 1),
                authority=str(row.get("authority") or "connector"),
                current=bool(row.get("current")),
                path_rel_types=tuple(row.get("path_rel_types") or ()),
                root_causes=_ordered_titles(row.get("root_causes")),
                actions=_ordered_titles(row.get("actions")),
                verification=verification_text or None,
            )
            current = best.get(hit.chunk_id)
            if current is None or _hit_rank(hit) < _hit_rank(current):
                best[hit.chunk_id] = hit
        return sorted(best.values(), key=_hit_rank)[:limit]

    def match_issue_keys(
        self,
        *,
        tenant_id: int,
        project_id: int | None,
        tokens: list[str],
        as_of: datetime | None = None,
        min_hits: int = 2,
        limit: int = 3,
        allowed_project_ids: list[int] | None = None,
    ) -> list[str]:
        if len(tokens) < min_hits:
            return []
        as_of = as_of or _now()
        rows = self._run(
            MATCH_ISSUE_KEYS,
            tenant_id=tenant_id,
            project_id=project_id,
            allowed_project_ids=allowed_project_ids,
            tokens=tokens,
            as_of=_iso(as_of),
            min_hits=min_hits,
            limit=max(limit, 1),
        )
        seen: list[str] = []
        for row in rows:
            issue_key = str(row.get("issue_key") or "")
            if issue_key and issue_key not in seen:
                seen.append(issue_key)
        return seen

    def clear_contexto_nodes(self, *, tenant_id: int | None = None) -> int:
        rows = self._run(CLEAR_CONTEXTO, tenant_id=tenant_id)
        return int(rows[0]["deleted"]) if rows else 0


@lru_cache(maxsize=1)
def get_context_graph_store() -> ContextGraphStore:
    settings = get_settings()
    if not settings.rag_context_graph_enabled:
        return NullContextGraphStore()
    backend = (settings.context_graph_store or "neo4j").lower()
    if backend == "memory":
        store = InMemoryContextGraphStore()
        store.initialize_schema()
        return store
    try:
        store = Neo4jContextGraphStore()
        store.initialize_schema()
        return store
    except Exception as exc:
        logger.warning("context_graph_store_unavailable", error=str(exc))
        return NullContextGraphStore()


def reset_context_graph_store() -> None:
    get_context_graph_store.cache_clear()
