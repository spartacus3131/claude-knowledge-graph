"""
Knowledge Graph Extractor
=========================
Reads unstructured text from `sources` rows, uses Claude `tool_use` to extract
entities and typed relationships, and writes them back to the database.

Key design decisions:
  1. Structured output via `tool_use` — the tool schema is built from config.yaml,
     so Claude is forced to emit JSON matching your domain.
  2. Canonical name injection — before each extraction we look up the top N
     most-mentioned entities and inject them into the system prompt. Claude
     sees "QuickBooks Online" already exists and reuses it instead of emitting
     "QB" or "QBO" as a new entity. This is the single biggest quality lever.
  3. Alias resolution on write — case-insensitive match + alias lookup before
     inserting a new entity.

Usage:
    python extractor.py                 # extract from all unprocessed sources
    python extractor.py --source-id 42  # extract from one source only
    python extractor.py --limit 10

Env:
    ANTHROPIC_API_KEY   required
    DATABASE_PATH       optional, default ./kg.db
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any

import yaml
from anthropic import Anthropic

ROOT = Path(__file__).resolve().parent
DB_PATH = os.environ.get("DATABASE_PATH", str(ROOT / "kg.db"))
CONFIG_PATH = ROOT / "config.yaml"
if not CONFIG_PATH.exists():
    CONFIG_PATH = ROOT / "config.example.yaml"


def load_config() -> dict[str, Any]:
    with open(CONFIG_PATH) as f:
        return yaml.safe_load(f)


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def build_extraction_tool(config: dict[str, Any]) -> dict[str, Any]:
    """Turn config.yaml into an Anthropic tool_use tool definition."""
    entity_type_names = [et["name"] for et in config["entity_types"]]
    relationship_type_names = [rt["name"] for rt in config["relationship_types"]]

    entity_descriptions = "\n".join(
        f"- {et['name']}: {et['description']} (e.g. {', '.join(et.get('examples', []))})"
        for et in config["entity_types"]
    )
    relationship_descriptions = "\n".join(
        f"- {rt['name']}: {rt['description']} (e.g. {rt.get('example', '')})"
        for rt in config["relationship_types"]
    )

    return {
        "name": "emit_knowledge_graph",
        "description": (
            "Emit entities and typed relationships extracted from the document.\n\n"
            f"Entity types:\n{entity_descriptions}\n\n"
            f"Relationship types:\n{relationship_descriptions}\n\n"
            "IMPORTANT:\n"
            "- Reuse canonical names from the KNOWN ENTITIES list whenever the "
            "document references the same thing, even by an abbreviation or variant.\n"
            "- Only emit entities actually mentioned in the document.\n"
            "- Keep context snippets short (one sentence)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "entities": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "canonical_name": {"type": "string"},
                            "entity_type": {"type": "string", "enum": entity_type_names},
                            "description": {"type": "string"},
                            "context": {"type": "string"},
                        },
                        "required": ["canonical_name", "entity_type"],
                    },
                },
                "relationships": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "source_entity": {"type": "string"},
                            "target_entity": {"type": "string"},
                            "relationship_type": {
                                "type": "string",
                                "enum": relationship_type_names,
                            },
                            "strength": {
                                "type": "string",
                                "enum": ["strong", "moderate", "weak"],
                            },
                            "context": {"type": "string"},
                        },
                        "required": [
                            "source_entity",
                            "target_entity",
                            "relationship_type",
                        ],
                    },
                },
            },
            "required": ["entities", "relationships"],
        },
    }


def top_entities(conn: sqlite3.Connection, limit: int) -> list[sqlite3.Row]:
    return conn.execute(
        "SELECT canonical_name, entity_type, mention_count "
        "FROM entities ORDER BY mention_count DESC LIMIT ?",
        (limit,),
    ).fetchall()


def resolve_entity(
    conn: sqlite3.Connection, name: str, entity_type: str
) -> int | None:
    """Find an existing entity by canonical name or alias. Case-insensitive."""
    row = conn.execute(
        "SELECT id FROM entities WHERE LOWER(canonical_name) = LOWER(?) AND entity_type = ?",
        (name, entity_type),
    ).fetchone()
    if row:
        return row["id"]
    row = conn.execute(
        "SELECT e.id FROM entities e "
        "JOIN entity_aliases a ON a.entity_id = e.id "
        "WHERE LOWER(a.alias) = LOWER(?) AND e.entity_type = ?",
        (name, entity_type),
    ).fetchone()
    return row["id"] if row else None


def upsert_entity(
    conn: sqlite3.Connection,
    name: str,
    entity_type: str,
    description: str | None,
    source_id: int,
    source_date: str | None,
) -> int:
    existing_id = resolve_entity(conn, name, entity_type)
    if existing_id:
        conn.execute(
            "UPDATE entities SET mention_count = mention_count + 1, "
            "last_seen_source_id = ?, last_seen_date = COALESCE(?, last_seen_date), "
            "updated_at = datetime('now') WHERE id = ?",
            (source_id, source_date, existing_id),
        )
        return existing_id
    cur = conn.execute(
        "INSERT INTO entities (canonical_name, entity_type, description, "
        "first_seen_source_id, first_seen_date, last_seen_source_id, last_seen_date) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (name, entity_type, description, source_id, source_date, source_id, source_date),
    )
    return cur.lastrowid


def record_mention(
    conn: sqlite3.Connection, entity_id: int, source_id: int, context: str | None
) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO entity_mentions (entity_id, source_id, mention_context) "
        "VALUES (?, ?, ?)",
        (entity_id, source_id, context),
    )


def record_relationship(
    conn: sqlite3.Connection,
    source_entity_id: int,
    target_entity_id: int,
    rel_type: str,
    source_id: int,
    context: str | None,
    strength: str | None,
    source_date: str | None,
) -> None:
    conn.execute(
        "INSERT INTO entity_relationships "
        "(source_entity_id, target_entity_id, relationship_type, source_id, "
        "context, strength, first_seen_date, last_seen_date) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            source_entity_id,
            target_entity_id,
            rel_type,
            source_id,
            context,
            strength,
            source_date,
            source_date,
        ),
    )


def extract_one(
    client: Anthropic,
    conn: sqlite3.Connection,
    config: dict[str, Any],
    source: sqlite3.Row,
) -> dict[str, int]:
    tool = build_extraction_tool(config)

    known = top_entities(conn, config.get("top_entities_injected", 200))
    known_block = (
        "\n".join(
            f"- {r['canonical_name']} ({r['entity_type']}, seen {r['mention_count']}x)"
            for r in known
        )
        or "(none yet)"
    )

    system = (
        "You extract a knowledge graph from a document. Use the emit_knowledge_graph "
        "tool to return entities and relationships.\n\n"
        f"KNOWN ENTITIES (reuse these canonical names when appropriate):\n{known_block}"
    )

    response = client.messages.create(
        model=config.get("model", "claude-sonnet-4-6"),
        max_tokens=4096,
        tools=[tool],
        tool_choice={"type": "tool", "name": "emit_knowledge_graph"},
        system=system,
        messages=[
            {
                "role": "user",
                "content": (
                    f"Document title: {source['title']}\n"
                    f"Outcome: {source['outcome']}\n"
                    f"Date: {source['source_date']}\n\n"
                    f"---\n{source['raw_text']}\n---"
                ),
            }
        ],
    )

    payload: dict[str, Any] | None = None
    for block in response.content:
        if block.type == "tool_use" and block.name == "emit_knowledge_graph":
            payload = block.input
            break
    if not payload:
        return {"entities": 0, "relationships": 0}

    entity_name_to_id: dict[tuple[str, str], int] = {}
    for ent in payload.get("entities", []):
        eid = upsert_entity(
            conn,
            ent["canonical_name"],
            ent["entity_type"],
            ent.get("description"),
            source["id"],
            source["source_date"],
        )
        record_mention(conn, eid, source["id"], ent.get("context"))
        entity_name_to_id[(ent["canonical_name"].lower(), ent["entity_type"])] = eid

    rel_count = 0
    for rel in payload.get("relationships", []):
        src_id = None
        tgt_id = None
        for (nm, _etype), eid in entity_name_to_id.items():
            if nm == rel["source_entity"].lower():
                src_id = eid
            if nm == rel["target_entity"].lower():
                tgt_id = eid
        if src_id is None:
            src_id = resolve_entity(conn, rel["source_entity"], "company") or resolve_entity(
                conn, rel["source_entity"], "person"
            )
        if tgt_id is None:
            tgt_id = resolve_entity(conn, rel["target_entity"], "software") or resolve_entity(
                conn, rel["target_entity"], "pain_point"
            )
        if src_id and tgt_id:
            record_relationship(
                conn,
                src_id,
                tgt_id,
                rel["relationship_type"],
                source["id"],
                rel.get("context"),
                rel.get("strength"),
                source["source_date"],
            )
            rel_count += 1

    conn.commit()
    return {"entities": len(payload.get("entities", [])), "relationships": rel_count}


def pick_sources(
    conn: sqlite3.Connection, source_id: int | None, limit: int | None
) -> list[sqlite3.Row]:
    if source_id is not None:
        return conn.execute(
            "SELECT * FROM sources WHERE id = ?", (source_id,)
        ).fetchall()
    sql = (
        "SELECT s.* FROM sources s "
        "LEFT JOIN entity_mentions m ON m.source_id = s.id "
        "WHERE m.id IS NULL "
        "ORDER BY s.source_date DESC"
    )
    params: tuple = ()
    if limit:
        sql += " LIMIT ?"
        params = (limit,)
    return conn.execute(sql, params).fetchall()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-id", type=int)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()

    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY not set", file=sys.stderr)
        return 1

    config = load_config()
    client = Anthropic()
    conn = connect()

    sources = pick_sources(conn, args.source_id, args.limit)
    if not sources:
        print("No sources to process")
        return 0

    totals = {"entities": 0, "relationships": 0}
    for s in sources:
        print(f"Extracting source {s['id']}: {s['title']}")
        result = extract_one(client, conn, config, s)
        totals["entities"] += result["entities"]
        totals["relationships"] += result["relationships"]
        print(f"  -> {result['entities']} entities, {result['relationships']} relationships")

    print(f"\nDone. Total: {totals['entities']} entities, {totals['relationships']} relationships.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
