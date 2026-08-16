"""Cached Neo4j driver lifecycle."""

from __future__ import annotations

from functools import lru_cache

from neo4j import Driver, GraphDatabase

from app.config import get_settings
from app.logging import get_logger

logger = get_logger(__name__)


@lru_cache(maxsize=1)
def get_neo4j_driver() -> Driver:
    settings = get_settings()
    driver = GraphDatabase.driver(
        settings.neo4j_uri,
        auth=(settings.neo4j_username, settings.neo4j_password),
        connection_timeout=settings.context_graph_query_timeout_seconds,
    )
    logger.info("neo4j_driver_created", uri=settings.neo4j_uri)
    return driver


def close_neo4j_driver() -> None:
    try:
        driver = get_neo4j_driver()
    except Exception:
        get_neo4j_driver.cache_clear()
        return
    try:
        driver.close()
    finally:
        get_neo4j_driver.cache_clear()
