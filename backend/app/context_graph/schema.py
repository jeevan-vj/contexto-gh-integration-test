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

_TRAVERSE_REL_TYPES = (
    "BELONGS_TO|RESOLVED_BY|HAS_ROOT_CAUSE|HAS_ACTION|VERIFIED_BY|"
    "SUPPORTED_BY|DERIVED_FROM|HAS_FACT"
)
_TRAVERSE_HOP_CAP = 5


def traverse_evidence_cypher(max_hops: int) -> str:
    """Static Cypher with a clamped hop depth. Neo4j cannot parameterize *1..n."""
    hops = max(1, min(int(max_hops), _TRAVERSE_HOP_CAP))
    return """
MATCH (seed:ContextNode)
WHERE seed.tenant_id = $tenant_id
  AND ($project_id IS NULL OR seed.project_id = $project_id)
  AND (
    seed.node_id IN $seed_node_ids
    OR coalesce(seed.issue_key, '') IN $issue_keys
    OR coalesce(seed.chunk_id, '') IN $chunk_ids
  )
  AND seed.valid_from <= $as_of
  AND (seed.valid_to IS NULL OR seed.valid_to > $as_of)
OPTIONAL MATCH path = (seed)-[r:__RELS__*1..__HOPS__]-(linked:EvidenceChunk)""".replace(
        "__RELS__", _TRAVERSE_REL_TYPES
    ).replace("__HOPS__", str(hops)) + """
WHERE linked.tenant_id = $tenant_id
  AND ($project_id IS NULL OR linked.project_id = $project_id)
  AND linked.valid_from <= $as_of
  AND (linked.valid_to IS NULL OR linked.valid_to > $as_of)
  AND ALL(rel IN relationships(path) WHERE rel.tenant_id = $tenant_id
        AND rel.valid_from <= $as_of
        AND (rel.valid_to IS NULL OR rel.valid_to > $as_of))
  AND ALL(node IN nodes(path) WHERE node.tenant_id = $tenant_id
        AND ($project_id IS NULL OR node.project_id = $project_id)
        AND node.valid_from <= $as_of
        AND (node.valid_to IS NULL OR node.valid_to > $as_of))
WITH linked, path
WHERE linked IS NOT NULL
WITH linked.chunk_id AS chunk_id,
     length(path) AS hops,
     coalesce(linked.authority, 'connector') AS authority,
     linked.valid_to IS NULL AS current,
     [rel IN relationships(path) | type(rel)] AS path_rel_types
ORDER BY current DESC,
         CASE WHEN 'RESOLVED_BY' IN path_rel_types THEN 0 ELSE 1 END,
         CASE WHEN authority = 'human_approved' THEN 0 ELSE 1 END,
         hops ASC
WITH chunk_id, collect({
    hops: hops,
    authority: authority,
    current: current,
    path_rel_types: path_rel_types
})[0] AS best
RETURN chunk_id,
       best.hops AS hops,
       best.authority AS authority,
       best.current AS current,
       best.path_rel_types AS path_rel_types
ORDER BY best.current DESC,
         CASE WHEN 'RESOLVED_BY' IN best.path_rel_types THEN 0 ELSE 1 END,
         CASE WHEN best.authority = 'human_approved' THEN 0 ELSE 1 END,
         best.hops ASC
LIMIT $limit
"""


TRAVERSE_EVIDENCE = traverse_evidence_cypher(3)

MATCH_ISSUE_KEYS = """
MATCH (n:Incident)
WHERE n.tenant_id = $tenant_id
  AND ($project_id IS NULL OR n.project_id = $project_id)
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
