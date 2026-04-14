"""
Knowledge Graph Query Methods
=============================
Ten ready-made query methods plus natural-language-to-SQL via Claude.

Usage (as a library):
    from query import KnowledgeGraph
    kg = KnowledgeGraph("kg.db")
    kg.entities_by_outcome("pain_point", "lost", limit=10)
    kg.ask("Which pain points appear most in deals we lost?")

Usage (as a CLI):
    python query.py summary
    python query.py search "QuickBooks"
    python query.py neighbors "Acme Corp"
    python query.py ask "Which pain points appear most in deals we lost?"
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
DB_PATH = os.environ.get("DATABASE_PATH", str(ROOT / "kg.db"))


class KnowledgeGraph:
    def __init__(self, db_path: str = DB_PATH) -> None:
        self.db_path = db_path

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    # 1. Find entities by name or type.
    def search_entities(
        self, query: str, entity_type: str | None = None, limit: int = 25
    ) -> list[dict]:
        conn = self._conn()
        sql = (
            "SELECT id, canonical_name, entity_type, mention_count "
            "FROM entities WHERE canonical_name LIKE ?"
        )
        params: list[Any] = [f"%{query}%"]
        if entity_type:
            sql += " AND entity_type = ?"
            params.append(entity_type)
        sql += " ORDER BY mention_count DESC LIMIT ?"
        params.append(limit)
        return [dict(r) for r in conn.execute(sql, params)]

    # 2. Get all entities connected to a given entity.
    def neighbors(self, entity_name: str, limit: int = 50) -> list[dict]:
        conn = self._conn()
        return [
            dict(r)
            for r in conn.execute(
                "SELECT e2.canonical_name AS neighbor, e2.entity_type, "
                "r.relationship_type, r.strength "
                "FROM entities e1 "
                "JOIN entity_relationships r "
                "  ON r.source_entity_id = e1.id OR r.target_entity_id = e1.id "
                "JOIN entities e2 "
                "  ON (e2.id = r.target_entity_id AND r.source_entity_id = e1.id) "
                "  OR (e2.id = r.source_entity_id AND r.target_entity_id = e1.id) "
                "WHERE LOWER(e1.canonical_name) = LOWER(?) "
                "LIMIT ?",
                (entity_name, limit),
            )
        ]

    # 3. Entities that appear in the same sources as a given entity.
    def co_occurring_entities(self, entity_name: str, limit: int = 25) -> list[dict]:
        conn = self._conn()
        return [
            dict(r)
            for r in conn.execute(
                "SELECT e2.canonical_name, e2.entity_type, COUNT(*) AS co_occurrences "
                "FROM entities e1 "
                "JOIN entity_mentions m1 ON m1.entity_id = e1.id "
                "JOIN entity_mentions m2 ON m2.source_id = m1.source_id AND m2.entity_id != e1.id "
                "JOIN entities e2 ON e2.id = m2.entity_id "
                "WHERE LOWER(e1.canonical_name) = LOWER(?) "
                "GROUP BY e2.id ORDER BY co_occurrences DESC LIMIT ?",
                (entity_name, limit),
            )
        ]

    # 4. Chronological view of when an entity was mentioned.
    def entity_timeline(self, entity_name: str) -> list[dict]:
        conn = self._conn()
        return [
            dict(r)
            for r in conn.execute(
                "SELECT s.source_date, s.title, s.outcome, m.mention_context "
                "FROM entity_mentions m "
                "JOIN entities e ON e.id = m.entity_id "
                "JOIN sources s ON s.id = m.source_id "
                "WHERE LOWER(e.canonical_name) = LOWER(?) "
                "ORDER BY s.source_date ASC",
                (entity_name,),
            )
        ]

    # 5. Filter entities by outcome of the sources they appeared in.
    def entities_by_outcome(
        self, entity_type: str, outcome: str, limit: int = 25
    ) -> list[dict]:
        conn = self._conn()
        return [
            dict(r)
            for r in conn.execute(
                "SELECT e.canonical_name, COUNT(DISTINCT s.id) AS source_count "
                "FROM entities e "
                "JOIN entity_mentions m ON m.entity_id = e.id "
                "JOIN sources s ON s.id = m.source_id "
                "WHERE e.entity_type = ? AND s.outcome = ? "
                "GROUP BY e.id ORDER BY source_count DESC LIMIT ?",
                (entity_type, outcome, limit),
            )
        ]

    # 6. Pain point frequency cross-referenced with outcome.
    def pain_points_by_outcome(self, outcome: str = "lost", limit: int = 15) -> list[dict]:
        return self.entities_by_outcome("pain_point", outcome, limit)

    # 7. Software stack frequency with outcome breakdown.
    def software_stack_frequency(self, limit: int = 25) -> list[dict]:
        conn = self._conn()
        return [
            dict(r)
            for r in conn.execute(
                "SELECT e.canonical_name, e.mention_count, "
                "SUM(CASE WHEN s.outcome = 'won' THEN 1 ELSE 0 END) AS won, "
                "SUM(CASE WHEN s.outcome = 'lost' THEN 1 ELSE 0 END) AS lost, "
                "SUM(CASE WHEN s.outcome = 'stalled' THEN 1 ELSE 0 END) AS stalled "
                "FROM entities e "
                "JOIN entity_mentions m ON m.entity_id = e.id "
                "JOIN sources s ON s.id = m.source_id "
                "WHERE e.entity_type = 'software' "
                "GROUP BY e.id ORDER BY e.mention_count DESC LIMIT ?",
                (limit,),
            )
        ]

    # 8. Count of relationships by type.
    def relationship_stats(self) -> list[dict]:
        conn = self._conn()
        return [
            dict(r)
            for r in conn.execute(
                "SELECT relationship_type, COUNT(*) AS count "
                "FROM entity_relationships GROUP BY relationship_type ORDER BY count DESC"
            )
        ]

    # 9. Count of entities by type.
    def entity_stats(self) -> list[dict]:
        conn = self._conn()
        return [
            dict(r)
            for r in conn.execute(
                "SELECT entity_type, COUNT(*) AS count, SUM(mention_count) AS total_mentions "
                "FROM entities GROUP BY entity_type ORDER BY count DESC"
            )
        ]

    # 10. Overall graph summary.
    def graph_summary(self) -> dict:
        conn = self._conn()
        return {
            "sources": conn.execute("SELECT COUNT(*) AS n FROM sources").fetchone()["n"],
            "entities": conn.execute("SELECT COUNT(*) AS n FROM entities").fetchone()["n"],
            "relationships": conn.execute(
                "SELECT COUNT(*) AS n FROM entity_relationships"
            ).fetchone()["n"],
            "mentions": conn.execute(
                "SELECT COUNT(*) AS n FROM entity_mentions"
            ).fetchone()["n"],
            "by_entity_type": self.entity_stats(),
            "by_relationship_type": self.relationship_stats(),
        }

    # 11. Natural-language querying. Feed the schema to Claude, get SELECT back.
    def ask(self, question: str) -> dict:
        from anthropic import Anthropic

        conn = self._conn()
        schema_sql = "\n".join(
            r["sql"] or ""
            for r in conn.execute(
                "SELECT sql FROM sqlite_master "
                "WHERE type IN ('table','index') AND sql IS NOT NULL"
            )
        )

        client = Anthropic()
        response = client.messages.create(
            model=os.environ.get("CLAUDE_MODEL", "claude-sonnet-4-6"),
            max_tokens=1024,
            system=(
                "You translate natural-language questions into a single SQLite SELECT "
                "statement against the schema below. Return ONLY the SQL, no prose, "
                "no code fences. The query MUST start with SELECT and MUST NOT "
                "modify data.\n\n"
                f"Schema:\n{schema_sql}"
            ),
            messages=[{"role": "user", "content": question}],
        )
        sql = response.content[0].text.strip().strip("`")
        if sql.lower().startswith("sql"):
            sql = sql[3:].strip()
        if not sql.lower().lstrip().startswith("select"):
            return {"error": "Generated query was not a SELECT", "sql": sql}

        try:
            rows = [dict(r) for r in conn.execute(sql)]
        except sqlite3.Error as e:
            return {"error": str(e), "sql": sql}
        return {"sql": sql, "rows": rows}


def _cli() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("summary")
    p = sub.add_parser("search"); p.add_argument("query"); p.add_argument("--type")
    p = sub.add_parser("neighbors"); p.add_argument("entity")
    p = sub.add_parser("co"); p.add_argument("entity")
    p = sub.add_parser("timeline"); p.add_argument("entity")
    p = sub.add_parser("pain-by-outcome"); p.add_argument("--outcome", default="lost")
    sub.add_parser("software")
    p = sub.add_parser("ask"); p.add_argument("question")

    args = parser.parse_args()
    kg = KnowledgeGraph()

    if args.cmd == "summary":
        out = kg.graph_summary()
    elif args.cmd == "search":
        out = kg.search_entities(args.query, entity_type=args.type)
    elif args.cmd == "neighbors":
        out = kg.neighbors(args.entity)
    elif args.cmd == "co":
        out = kg.co_occurring_entities(args.entity)
    elif args.cmd == "timeline":
        out = kg.entity_timeline(args.entity)
    elif args.cmd == "pain-by-outcome":
        out = kg.pain_points_by_outcome(args.outcome)
    elif args.cmd == "software":
        out = kg.software_stack_frequency()
    elif args.cmd == "ask":
        out = kg.ask(args.question)
    else:
        print("Unknown command", file=sys.stderr); return 1

    print(json.dumps(out, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(_cli())
