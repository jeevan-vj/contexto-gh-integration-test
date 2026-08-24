#!/usr/bin/env bash

# Isolated local-development runtime. Daily production stays on
# 127.0.0.1:3000 / :8000 and the contexto_*_data volumes.

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEV_COMPOSE_FILE="${ROOT_DIR}/docker-compose.dev.yml"
DEV_UI_PORT="${DEV_UI_PORT:-3100}"
DEV_API_PORT="${DEV_API_PORT:-8100}"
DEV_POSTGRES_PORT="${DEV_POSTGRES_PORT:-5433}"
DEV_QDRANT_PORT="${DEV_QDRANT_PORT:-6334}"
DEV_REDIS_PORT="${DEV_REDIS_PORT:-6380}"
DEV_NEO4J_BOLT_PORT="${DEV_NEO4J_BOLT_PORT:-7688}"
DEV_NEO4J_HTTP_PORT="${DEV_NEO4J_HTTP_PORT:-7475}"

apply_dev_runtime_overrides() {
  export DATABASE_URL="postgresql+psycopg://contexto:contexto@127.0.0.1:${DEV_POSTGRES_PORT}/contexto"
  export QDRANT_URL="http://127.0.0.1:${DEV_QDRANT_PORT}"
  export REDIS_URL="redis://127.0.0.1:${DEV_REDIS_PORT}/0"
  export CELERY_BROKER_URL="redis://127.0.0.1:${DEV_REDIS_PORT}/0"
  export NEO4J_URI="bolt://127.0.0.1:${DEV_NEO4J_BOLT_PORT}"
  export BACKEND_CORS_ORIGINS_STR="http://localhost:${DEV_UI_PORT},http://127.0.0.1:${DEV_UI_PORT}"
  export NEXT_PUBLIC_API_BASE_URL="http://127.0.0.1:${DEV_API_PORT}"
  export FRONTEND_BASE_URL="http://127.0.0.1:${DEV_UI_PORT}"
  export CONNECTOR_OAUTH_REDIRECT_URI="http://127.0.0.1:${DEV_API_PORT}/api/connectors/oauth/callback"
}

_tag_if_missing() {
  local target="$1"
  shift
  if docker image inspect "${target}" >/dev/null 2>&1; then
    return 0
  fi
  local source
  for source in "$@"; do
    if docker image inspect "${source}" >/dev/null 2>&1; then
      docker image tag "${source}" "${target}"
      echo "[dev] Tagged ${source} -> ${target}"
      return 0
    fi
  done
  echo "[dev][fail] Missing ${target}. Cache a postgres/qdrant/redis/neo4j image and retag it, or run scripts/deploy-prod.sh once." >&2
  return 1
}

_ensure_neo4j_image() {
  if docker image inspect contexto-local/neo4j:5.26 >/dev/null 2>&1; then
    return 0
  fi
  local source
  for source in \
    neo4j:5.26.0-community \
    public.ecr.aws/docker/library/neo4j:5.26.0-community \
    mirror.gcr.io/library/neo4j:5.26.0-community
  do
    if docker image inspect "${source}" >/dev/null 2>&1; then
      docker image tag "${source}" contexto-local/neo4j:5.26
      echo "[dev] Tagged ${source} -> contexto-local/neo4j:5.26"
      return 0
    fi
  done
  echo "[dev] Pulling Neo4j Community from public.ecr.aws (Docker Hub blobs may be blocked)"
  if docker pull public.ecr.aws/docker/library/neo4j:5.26.0-community; then
    docker image tag public.ecr.aws/docker/library/neo4j:5.26.0-community contexto-local/neo4j:5.26
    docker image tag public.ecr.aws/docker/library/neo4j:5.26.0-community neo4j:5.26.0-community
    echo "[dev] Tagged public.ecr.aws/docker/library/neo4j:5.26.0-community -> contexto-local/neo4j:5.26"
    return 0
  fi
  echo "[dev][fail] Missing contexto-local/neo4j:5.26. Pull with:" >&2
  echo "  docker pull public.ecr.aws/docker/library/neo4j:5.26.0-community" >&2
  echo "  docker tag public.ecr.aws/docker/library/neo4j:5.26.0-community contexto-local/neo4j:5.26" >&2
  return 1
}

ensure_dev_images() {
  _tag_if_missing contexto-local/postgres:16.11 postgres:16-alpine postgres:16.11-alpine
  _tag_if_missing contexto-local/qdrant:1.17.0 qdrant/qdrant:latest qdrant/qdrant:v1.17.0
  _tag_if_missing contexto-local/redis:7 redis:7-alpine redis:7.4-alpine
  _ensure_neo4j_image
}

compose_dev() {
  docker compose -f "${DEV_COMPOSE_FILE}" "$@"
}

start_dev_infra() {
  ensure_dev_images
  echo "[dev] Starting isolated infrastructure on ${DEV_POSTGRES_PORT}/${DEV_QDRANT_PORT}/${DEV_REDIS_PORT}/${DEV_NEO4J_BOLT_PORT}"
  compose_dev up -d postgres qdrant redis neo4j

  echo "[dev] Waiting for Qdrant ..."
  until curl -fsS "http://127.0.0.1:${DEV_QDRANT_PORT}/healthz" >/dev/null 2>&1; do
    sleep 1
  done

  echo "[dev] Waiting for Postgres ..."
  until compose_dev exec -T postgres pg_isready -U contexto >/dev/null 2>&1; do
    sleep 1
  done

  echo "[dev] Waiting for Redis ..."
  until compose_dev exec -T redis redis-cli ping 2>/dev/null | grep -q PONG; do
    sleep 1
  done

  echo "[dev] Waiting for Neo4j ..."
  until compose_dev exec -T neo4j wget --no-verbose --tries=1 --spider http://localhost:7474 >/dev/null 2>&1; do
    sleep 2
  done
}
