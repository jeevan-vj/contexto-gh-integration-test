"""Static parameterized Cypher for Contexto-managed Neo4j schema."""

SCHEMA_STATEMENTS = (
    "CREATE CONSTRAINT contexto_node_id IF NOT EXISTS "
    "FOR (n:ContextNode) REQUIRE n.node_id IS UNIQUE",
    "CREATE INDEX contexto_tenant_project IF NOT EXISTS "
    "FOR (n:ContextNode) ON (n.tenant_id, n.project_id)",
    "CREATE INDEX contexto_issue_key IF NOT EXISTS "
    "FOR (n:Incident) ON (n.issue_key)",
    "CREATE INDEX contexto_chunk_id IF NOT EXISTS "
    "FOR (n:EvidenceChunk) ON (n.chunk_id)",
    "CREATE INDEX contexto_valid_from IF NOT EXISTS "
    "FOR (n:ContextNode) ON (n.valid_from)",
    "CREATE INDEX contexto_valid_to IF NOT EXISTS "
    "FOR (n:ContextNode) ON (n.valid_to)",
)

MERGE_NODE = """
MERGE (n:ContextNode {node_id: $node_id})
SET n += $props
WITH n
CALL apoc.create.addLabels(n, $labels) YIELD node
RETURN node.node_id AS node_id
"""

# APOC is not guaranteed on Community. Use SET labels via a fixed allow-list instead.
MERGE_NODE_NO_APOC = """
MERGE (n:ContextNode {node_id: $node_id})
SET n += $props
RETURN n.node_id AS node_id
"""

SET_LABEL_STATEMENTS = {
    "Project": "MATCH (n:ContextNode {node_id: $node_id}) SET n:Project",
    "Incident": "MATCH (n:ContextNode {node_id: $node_id}) SET n:Incident",
    "IncidentResolution": "MATCH (n:ContextNode {node_id: $node_id}) SET n:IncidentResolution",
    "RootCause": "MATCH (n:ContextNode {node_id: $node_id}) SET n:RootCause",
    "ResolutionAction": "MATCH (n:ContextNode {node_id: $node_id}) SET n:ResolutionAction",
    "Verification": "MATCH (n:ContextNode {node_id: $node_id}) SET n:Verification",
    "EvidenceChunk": "MATCH (n:ContextNode {node_id: $node_id}) SET n:EvidenceChunk",
    "AutomationRun": "MATCH (n:ContextNode {node_id: $node_id}) SET n:AutomationRun",
    "Fact": "MATCH (n:ContextNode {node_id: $node_id}) SET n:Fact",
    "PullRequest": "MATCH (n:ContextNode {node_id: $node_id}) SET n:PullRequest",
}

MERGE_EDGE = """
MATCH (a:ContextNode {node_id: $source_id})
MATCH (b:ContextNode {node_id: $target_id})
MERGE (a)-[r:%s]->(b)
WITH r, r.valid_from AS old_from
SET r += $props
SET r.valid_from = CASE
  WHEN old_from IS NULL THEN r.valid_from
  WHEN $valid_from IS NULL OR old_from < $valid_from THEN old_from
  ELSE $valid_from
END
RETURN type(r) AS rel_type
"""

CLOSE_OPEN_FACTS = """
MATCH (parent:ContextNode {node_id: $parent_id})-[:HAS_FACT]->(fact:Fact)
WHERE fact.fact_type = $fact_type
  AND fact.valid_to IS NULL
SET fact.valid_to = $closed_at
RETURN count(fact) AS closed
"""

CLOSE_SOURCE_FACTS = """
MATCH (n:ContextNode)
WHERE n.tenant_id = $tenant_id
  AND n.project_id = $project_id
  AND n.source_name = $source_name
  AND ($source_type IS NULL OR n.source_type = $source_type)
  AND n.valid_to IS NULL
SET n.valid_to = $closed_at
WITH n
OPTIONAL MATCH (n)-[r]-()
WHERE r.valid_to IS NULL
SET r.valid_to = $closed_at
RETURN count(DISTINCT n) AS closed
"""

GET_NODE = """
MATCH (n:ContextNode {node_id: $node_id})
RETURN n
"""

COUNT_NODES = """
MATCH (n:ContextNode)
WHERE ($label IS NULL OR $label IN labels(n))
  AND ($tenant_id IS NULL OR n.tenant_id = $tenant_id)
RETURN count(n) AS count
"""

_TRAVERSE_HOP_CAP = 5


def _visible(alias: str) -> str:
    return (
        f"{alias}.tenant_id = $tenant_id "
        f"AND ($project_id IS NULL OR {alias}.project_id = $project_id) "
        f"AND ($allowed_project_ids IS NULL OR {alias}.project_id IN $allowed_project_ids) "
        f"AND {alias}.valid_from <= $as_of "
        f"AND ({alias}.valid_to IS NULL OR {alias}.valid_to > $as_of)"
    )


def project_visible(
    node_project_id: object,
    *,
    project_id: int | None,
    allowed_project_ids: list[int] | set[int] | tuple[int, ...] | None,
) -> bool:
    """Same project predicate as ``_visible`` for the in-memory store."""
    parsed: int | None
    if node_project_id is None or node_project_id == "":
        parsed = None
    else:
        try:
            parsed = int(node_project_id)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return False
    if project_id is not None and parsed != int(project_id):
        return False
    if allowed_project_ids is not None:
        allowed = {int(item) for item in allowed_project_ids}
        if parsed is None or parsed not in allowed:
            return False
    return True


def traverse_evidence_cypher(max_hops: int) -> str:
    """Directed patterns from an incident to its evidence and approved resolution.

    A variable-length undirected walk through BELONGS_TO reaches every other
    incident in the project. These patterns do not.
    """
    hops = max(1, min(int(max_hops), _TRAVERSE_HOP_CAP))
    resolution_branch = ""
    if hops >= 2:
        resolution_branch = f"""
UNION
MATCH (incident)-[r1:RESOLVED_BY]->(res:IncidentResolution)-[r2:SUPPORTED_BY]->(chunk:EvidenceChunk)
WHERE {_visible("res")}
  AND {_visible("chunk")}
  AND {_visible("r1")}
  AND {_visible("r2")}
RETURN chunk, 2 AS hops, [type(r1), type(r2)] AS path_rel_types, res AS resolution
"""
    cause_list = f"""[
         (resolution)-[cause_rel:HAS_ROOT_CAUSE]->(cause:RootCause)
         WHERE {_visible("cause")} AND {_visible("cause_rel")}
         | {{title: cause.title, ordinal: coalesce(cause.ordinal, 0)}}
       ]"""
    action_list = f"""[
         (resolution)-[action_rel:HAS_ACTION]->(action:ResolutionAction)
         WHERE {_visible("action")} AND {_visible("action_rel")}
         | {{title: action.title, ordinal: coalesce(action.ordinal, 0)}}
       ]"""
    verification_list = f"""head([
         (resolution)-[verify_rel:VERIFIED_BY]->(verification:Verification)
         WHERE {_visible("verification")} AND {_visible("verify_rel")}
         | verification.summary
       ])"""
    return f"""
MATCH (incident:Incident)
WHERE {_visible("incident")}
  AND (
    incident.node_id IN $seed_node_ids
    OR incident.issue_key IN $issue_keys
    OR EXISTS {{
      MATCH (incident)-[seed_rel:SUPPORTED_BY]->(seed_chunk:EvidenceChunk)
      WHERE (seed_chunk.chunk_id IN $chunk_ids OR seed_chunk.node_id IN $seed_node_ids)
        AND {_visible("seed_chunk")}
        AND {_visible("seed_rel")}
    }}
    OR EXISTS {{
      MATCH (incident)-[seed_res:RESOLVED_BY]->(seed_resolution:IncidentResolution)
            -[seed_sup:SUPPORTED_BY]->(seed_chunk:EvidenceChunk)
      WHERE (
          seed_chunk.chunk_id IN $chunk_ids
          OR seed_chunk.node_id IN $seed_node_ids
          OR seed_resolution.node_id IN $seed_node_ids
        )
        AND {_visible("seed_resolution")}
        AND {_visible("seed_chunk")}
        AND {_visible("seed_res")}
        AND {_visible("seed_sup")}
    }}
    OR EXISTS {{
      MATCH (incident)<-[seed_derived:DERIVED_FROM]-(seed_pr:PullRequest)
            -[seed_rel:SUPPORTED_BY]->(seed_chunk:EvidenceChunk)
      WHERE (
          seed_chunk.chunk_id IN $chunk_ids
          OR seed_chunk.node_id IN $seed_node_ids
          OR seed_pr.node_id IN $seed_node_ids
        )
        AND {_visible("seed_pr")}
        AND {_visible("seed_chunk")}
        AND {_visible("seed_derived")}
        AND {_visible("seed_rel")}
    }}
  )
CALL (incident) {{
  MATCH (incident)-[r:SUPPORTED_BY]->(chunk:EvidenceChunk)
  WHERE {_visible("chunk")}
    AND {_visible("r")}
  RETURN chunk, 1 AS hops, [type(r)] AS path_rel_types, null AS resolution
  {resolution_branch}
}}
WITH chunk, hops, path_rel_types, resolution
RETURN chunk.chunk_id AS chunk_id,
       hops,
       coalesce(chunk.authority, 'connector') AS authority,
       chunk.valid_to IS NULL AS current,
       path_rel_types,
       CASE WHEN resolution IS NULL THEN [] ELSE {cause_list} END AS root_causes,
       CASE WHEN resolution IS NULL THEN [] ELSE {action_list} END AS actions,
       CASE WHEN resolution IS NULL THEN null ELSE {verification_list} END AS verification
"""


TRAVERSE_EVIDENCE = traverse_evidence_cypher(3)

MATCH_ISSUE_KEYS = """
MATCH (n:Incident)
WHERE n.tenant_id = $tenant_id
  AND ($project_id IS NULL OR n.project_id = $project_id)
  AND ($allowed_project_ids IS NULL OR n.project_id IN $allowed_project_ids)
  AND n.valid_from <= $as_of
  AND (n.valid_to IS NULL OR n.valid_to > $as_of)
WITH n,
     size([token IN $tokens WHERE toLower(
       coalesce(n.search_text, '') + ' ' + coalesce(n.issue_key, '') + ' ' + coalesce(n.source_name, '')
     ) CONTAINS token]) AS hits
WHERE hits >= $min_hits AND coalesce(n.issue_key, '') <> ''
RETURN n.issue_key AS issue_key, hits
ORDER BY hits DESC, issue_key ASC
LIMIT $limit
"""

CLEAR_CONTEXTO = """
MATCH (n:ContextNode)
WHERE $tenant_id IS NULL OR n.tenant_id = $tenant_id
DETACH DELETE n
RETURN count(n) AS deleted
"""

HEALTH_QUERY = "RETURN 1 AS ok"
