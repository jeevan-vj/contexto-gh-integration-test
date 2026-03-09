#!/usr/bin/env python3
"""Migrate an existing single-vector Qdrant collection to hybrid (dense + sparse) named vectors.

Usage:
    python scripts/migrate_hybrid.py                  # dry-run by default
    python scripts/migrate_hybrid.py --execute        # actually perform migration
    python scripts/migrate_hybrid.py --batch-size 200 # control batch size
"""

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from qdrant_client.http import models as qm

from app.config import get_settings
from app.vectordb.client import get_qdrant_client
from app.vectordb.collections import get_embedding_dimension
from app.vectordb.sparse import embed_sparse


def _parse_args():
    parser = argparse.ArgumentParser(description="Migrate Qdrant collection to hybrid named vectors.")
    parser.add_argument("--execute", action="store_true", help="Actually perform migration (default is dry-run)")
    parser.add_argument("--batch-size", type=int, default=100, help="Points per batch during migration")
    return parser.parse_args()


def _scroll_all_points(client, collection_name: str, batch_size: int):
    """Yield all points from a collection via scroll API."""
    offset = None
    while True:
        points, next_offset = client.scroll(
            collection_name=collection_name,
            limit=batch_size,
            offset=offset,
            with_payload=True,
            with_vectors=True,
        )
        yield from points
        if next_offset is None:
            break
        offset = next_offset


def main():
    args = _parse_args()
    settings = get_settings()
    client = get_qdrant_client()

    source_collection = settings.qdrant_collection
    backup_collection = f"{source_collection}_pre_hybrid_backup"
    temp_collection = f"{source_collection}_hybrid_new"

    print(f"Source collection: {source_collection}")
    print(f"Backup will be:   {backup_collection}")
    print(f"Mode:             {'EXECUTE' if args.execute else 'DRY-RUN'}")
    print()

    collections = [c.name for c in client.get_collections().collections]
    if source_collection not in collections:
        print(f"ERROR: Collection '{source_collection}' does not exist.")
        sys.exit(1)

    info = client.get_collection(source_collection)
    point_count = info.points_count or 0
    print(f"Points to migrate: {point_count}")

    if point_count == 0:
        print("Collection is empty — nothing to migrate.")
        print("Just enable rag_hybrid_search_enabled=true and restart; the collection will be recreated.")
        sys.exit(0)

    vector_size = get_embedding_dimension()
    print(f"Dense vector dimension: {vector_size}")

    if not args.execute:
        print("\nDRY-RUN complete. Re-run with --execute to perform migration.")
        sys.exit(0)

    if temp_collection in collections:
        print(f"Deleting leftover temp collection '{temp_collection}'...")
        client.delete_collection(temp_collection)

    print(f"\nCreating hybrid collection '{temp_collection}'...")
    client.create_collection(
        collection_name=temp_collection,
        vectors_config={
            "dense": qm.VectorParams(size=vector_size, distance=qm.Distance.COSINE),
        },
        sparse_vectors_config={
            "sparse": qm.SparseVectorParams(modifier=qm.Modifier.IDF),
        },
    )

    for field_name in ["tenant_id", "project_id", "source_type", "source_name", "file_path", "created_at"]:
        schema_type = qm.PayloadSchemaType.INTEGER if field_name == "created_at" else qm.PayloadSchemaType.KEYWORD
        try:
            client.create_payload_index(
                collection_name=temp_collection,
                field_name=field_name,
                field_schema=schema_type,
            )
        except Exception:
            pass

    print("Migrating points...")
    migrated = 0
    batch: list[qm.PointStruct] = []
    start_time = time.time()

    for point in _scroll_all_points(client, source_collection, args.batch_size):
        dense_vector = point.vector
        if isinstance(dense_vector, dict):
            dense_vector = dense_vector.get("") or dense_vector.get("dense")
            if dense_vector is None:
                print(f"  WARNING: Point {point.id} has unexpected vector format, skipping.")
                continue

        chunk_text = (point.payload or {}).get("chunk_text", "")
        batch.append((point, dense_vector, chunk_text))

        if len(batch) >= args.batch_size:
            _flush_batch(client, temp_collection, batch)
            migrated += len(batch)
            elapsed = time.time() - start_time
            rate = migrated / elapsed if elapsed > 0 else 0
            print(f"  Migrated {migrated}/{point_count} ({rate:.0f} pts/s)")
            batch = []

    if batch:
        _flush_batch(client, temp_collection, batch)
        migrated += len(batch)

    elapsed = time.time() - start_time
    print(f"\nMigrated {migrated} points in {elapsed:.1f}s")

    print(f"Renaming '{source_collection}' -> '{backup_collection}'...")
    if backup_collection in [c.name for c in client.get_collections().collections]:
        client.delete_collection(backup_collection)
    client.update_collection_aliases(
        change_aliases_operations=[
            qm.CreateAliasOperation(
                create_alias=qm.CreateAlias(
                    collection_name=source_collection,
                    alias_name=backup_collection,
                )
            ),
        ]
    )

    print(f"Renaming '{temp_collection}' -> '{source_collection}'...")
    client.update_collection_aliases(
        change_aliases_operations=[
            qm.CreateAliasOperation(
                create_alias=qm.CreateAlias(
                    collection_name=temp_collection,
                    alias_name=source_collection,
                )
            ),
        ]
    )

    print("\nMigration complete!")
    print(f"  Active collection: {source_collection} (hybrid)")
    print(f"  Backup collection: {backup_collection} (single-vector)")
    print("\nSet RAG_HYBRID_SEARCH_ENABLED=true in your .env and restart the backend.")


def _flush_batch(client, collection_name: str, batch: list):
    """Generate sparse vectors for a batch and upsert to the new collection."""
    texts = [item[2] for item in batch]
    sparse_vectors = embed_sparse(texts)

    points = []
    for (point, dense_vector, _text), sparse_vec in zip(batch, sparse_vectors, strict=True):
        points.append(
            qm.PointStruct(
                id=point.id,
                vector={
                    "dense": dense_vector,
                    "sparse": sparse_vec,
                },
                payload=point.payload,
            )
        )
    client.upsert(collection_name=collection_name, points=points)


if __name__ == "__main__":
    main()
