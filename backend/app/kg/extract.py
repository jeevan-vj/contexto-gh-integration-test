"""LLM-based entity and relation extraction from text chunks."""

import json
import re

from app.config import Settings, get_settings
from app.llm import get_chat_llm
from app.logging import get_logger


logger = get_logger(__name__)

EXTRACTION_SCHEMA = {
    "entities": [
        {"name": "string", "type": "PERSON|ORGANIZATION|CONCEPT|PRODUCT|LOCATION|EVENT"}
    ],
    "relations": [
        {"subject": "entity name", "predicate": "RELATION_TYPE", "object": "entity name"}
    ],
}

DEFAULT_RELATION_TYPES = "MENTIONS,RELATED_TO,PART_OF,WORKS_AT,DEFINES,DESCRIBES,REFERENCES"


def extract_entities_and_relations(
    text: str,
    settings: Settings | None = None,
    entity_types: str | None = None,
) -> tuple[list[dict], list[dict]]:
    """Extract entities and relations from text using LLM.

    Returns:
        (entities, relations) where entities are [{"name": str, "type": str}]
        and relations are [{"subject": str, "predicate": str, "object": str}]
    """
    if settings is None:
        settings = get_settings()
    if entity_types is None:
        entity_types = settings.kg_entity_types

    entities_str = entity_types.replace(",", ", ")
    prompt = f"""Extract entities and relationships from the following text for a knowledge graph.

Entity types (use only these): {entities_str}
Relation types: {DEFAULT_RELATION_TYPES} (or similar: MENTIONS, RELATED_TO, PART_OF, etc.)

Return a JSON object with exactly two keys: "entities" and "relations".
- entities: list of {{"name": "<entity name>", "type": "<entity type>"}}
- relations: list of {{"subject": "<entity name>", "predicate": "<relation type>", "object": "<entity name>"}}

Rules:
- Extract only concrete entities mentioned in the text (products, concepts, people, orgs, etc.)
- Relations must reference entity names that appear in the entities list
- Use UPPER_SNAKE_CASE for types
- Return valid JSON only, no markdown or explanation

Text:
---
{text[:4000]}
---

JSON:"""

    try:
        llm = get_chat_llm(settings, temperature=0)
        response = llm.invoke(prompt)
        raw = response.content.strip() if hasattr(response, "content") else str(response).strip()
        parsed = _parse_extraction_json(raw)
        entities = parsed.get("entities", [])
        relations = parsed.get("relations", [])
        valid_types = {t.strip().upper() for t in entity_types.split(",")}
        entities = [e for e in entities if _is_valid_entity(e, valid_types)]
        relations = [r for r in relations if _is_valid_relation(r, entities)]
        logger.info(
            "kg_extraction_done",
            entity_count=len(entities),
            relation_count=len(relations),
        )
        return entities, relations
    except Exception as e:
        logger.warning("kg_extraction_failed", error=str(e))
        return [], []


def _parse_extraction_json(raw: str) -> dict:
    """Parse JSON from LLM output, handling markdown code blocks."""
    cleaned = raw.strip()
    if "```" in cleaned:
        match = re.search(r"```(?:json)?\s*([\s\S]*?)```", cleaned)
        if match:
            cleaned = match.group(1).strip()
    return json.loads(cleaned)


def _is_valid_entity(e: dict, valid_types: set[str]) -> bool:
    name = e.get("name") if isinstance(e, dict) else None
    etype = (e.get("type") or "").strip().upper() if isinstance(e, dict) else ""
    return bool(name and isinstance(name, str) and name.strip() and etype in valid_types)


def _is_valid_relation(r: dict, entities: list[dict]) -> bool:
    if not isinstance(r, dict):
        return False
    subj = (r.get("subject") or "").strip()
    obj = (r.get("object") or "").strip()
    pred = (r.get("predicate") or "").strip()
    entity_names = {e.get("name", "").strip() for e in entities if isinstance(e, dict)}
    return bool(subj and obj and pred and subj in entity_names and obj in entity_names)
