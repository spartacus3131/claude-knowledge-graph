-- Knowledge Graph Schema
-- A generic, domain-agnostic schema for building a knowledge graph from
-- any source of unstructured text (sales calls, support tickets, user interviews,
-- podcast transcripts, research notes, etc.)
--
-- Core model:
--   sources         -- the raw documents (1 row per transcript/ticket/interview)
--   entities        -- canonical nodes (company, person, tool, pain_point, ...)
--   entity_aliases  -- non-canonical names that resolve to an entity ("QB" -> "QuickBooks Online")
--   entity_mentions -- edge between an entity and a source it appeared in
--   entity_relationships -- typed edges between two entities (USES, HAS_PAIN, COMPETES_WITH, ...)
--
-- Swap the domain by editing config.yaml, not this file. The schema is generic.

CREATE TABLE IF NOT EXISTS sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    external_id TEXT UNIQUE,          -- your source system's ID (Fathom call ID, Zendesk ticket, etc.)
    title TEXT,
    source_date TEXT,                  -- ISO8601
    outcome TEXT,                      -- free text: won|lost|stalled|open|resolved|churned|...
    raw_text TEXT,                     -- the transcript / ticket body / interview notes
    metadata_json TEXT,                -- any extra structured fields
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_sources_outcome ON sources(outcome);
CREATE INDEX IF NOT EXISTS idx_sources_date ON sources(source_date);

CREATE TABLE IF NOT EXISTS entities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    canonical_name TEXT NOT NULL,
    entity_type TEXT NOT NULL,         -- company|person|software|competitor|pain_point|service|vertical|...
    description TEXT,
    first_seen_source_id INTEGER,
    first_seen_date TEXT,
    last_seen_source_id INTEGER,
    last_seen_date TEXT,
    mention_count INTEGER NOT NULL DEFAULT 1,
    metadata_json TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (first_seen_source_id) REFERENCES sources(id),
    FOREIGN KEY (last_seen_source_id) REFERENCES sources(id)
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_entities_name_type ON entities(canonical_name, entity_type);
CREATE INDEX IF NOT EXISTS idx_entities_type ON entities(entity_type);
CREATE INDEX IF NOT EXISTS idx_entities_mentions ON entities(mention_count DESC);

CREATE TABLE IF NOT EXISTS entity_aliases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id INTEGER NOT NULL,
    alias TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (entity_id) REFERENCES entities(id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_entity_aliases_unique ON entity_aliases(entity_id, alias);

CREATE TABLE IF NOT EXISTS entity_mentions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_id INTEGER NOT NULL,
    source_id INTEGER NOT NULL,
    mention_context TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (entity_id) REFERENCES entities(id) ON DELETE CASCADE,
    FOREIGN KEY (source_id) REFERENCES sources(id) ON DELETE CASCADE
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_entity_mentions_unique ON entity_mentions(entity_id, source_id);
CREATE INDEX IF NOT EXISTS idx_entity_mentions_source ON entity_mentions(source_id);

CREATE TABLE IF NOT EXISTS entity_relationships (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_entity_id INTEGER NOT NULL,
    target_entity_id INTEGER NOT NULL,
    relationship_type TEXT NOT NULL,   -- uses|has_pain|competes_with|interested_in|works_at|evaluated|...
    source_id INTEGER,                  -- which document this edge was observed in
    context TEXT,
    strength TEXT,                      -- strong|moderate|weak
    first_seen_date TEXT,
    last_seen_date TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (source_entity_id) REFERENCES entities(id) ON DELETE CASCADE,
    FOREIGN KEY (target_entity_id) REFERENCES entities(id) ON DELETE CASCADE,
    FOREIGN KEY (source_id) REFERENCES sources(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_entity_rels_source ON entity_relationships(source_entity_id);
CREATE INDEX IF NOT EXISTS idx_entity_rels_target ON entity_relationships(target_entity_id);
CREATE INDEX IF NOT EXISTS idx_entity_rels_type ON entity_relationships(relationship_type);
