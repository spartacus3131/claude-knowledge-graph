# SETUP — claude-knowledge-graph

A working knowledge graph in ~10 minutes. SQLite + Claude `tool_use` + a handful of query methods. Swap the domain by editing `config.yaml` — the schema and extractor are generic.

## What you get

- **`schema.sql`** — sources, entities, aliases, mentions, typed relationships
- **`extractor.py`** — Claude `tool_use` extractor with canonical-name injection (the single biggest quality lever)
- **`query.py`** — 10 ready-made query methods + natural-language-to-SQL
- **`config.example.yaml`** — swap this to change your domain (sales calls, support tickets, user interviews, research notes)

## Prerequisites

- Python 3.10+
- `sqlite3` (ships with Python)
- Anthropic API key

## 1. Install

```bash
git clone https://github.com/spartacus3131/claude-knowledge-graph.git
cd claude-knowledge-graph
pip install anthropic pyyaml
cp config.example.yaml config.yaml
export ANTHROPIC_API_KEY=sk-ant-...
```

## 2. Create the database

```bash
sqlite3 kg.db < schema.sql
```

## 3. Load some sources

Insert each document as a row in `sources`. `raw_text` is the full transcript / ticket body / interview notes. `outcome` is optional — fill it in if you want outcome-correlated queries like "which pain points appear most in deals we lost?"

```python
import sqlite3
conn = sqlite3.connect("kg.db")
conn.execute("""
    INSERT INTO sources (external_id, title, source_date, outcome, raw_text)
    VALUES (?, ?, ?, ?, ?)
""", ("call-001", "Acme Corp Discovery", "2026-04-01", "won", transcript_text))
conn.commit()
```

Or bulk-load from a CSV — any tabular ingest works.

## 4. Extract the graph

```bash
python extractor.py            # process every unprocessed source
python extractor.py --limit 5  # one batch
```

Behind the scenes:

1. The tool schema is built from `config.yaml`, so Claude is forced to emit JSON matching your domain.
2. Before each extraction, the top 200 most-mentioned entities are injected into the system prompt so Claude reuses canonical names instead of creating variants. **"QB," "QBO," and "QuickBooks Online" all resolve to the same entity.** This is the single biggest quality lever — skip it and your graph fills with near-duplicates.
3. On write, resolution is case-insensitive with alias lookup.

## 5. Query

```bash
python query.py summary
python query.py search "QuickBooks"
python query.py neighbors "Acme Corp"
python query.py pain-by-outcome --outcome lost
python query.py ask "Which pain points appear most in deals we lost?"
```

Or as a library:

```python
from query import KnowledgeGraph
kg = KnowledgeGraph("kg.db")
print(kg.software_stack_frequency(limit=10))
```

The `ask()` method feeds the SQLite schema to Claude, gets back a SELECT, executes it, returns rows. No custom query builder needed — **the schema is the interface**.

## Customizing for your domain

Edit `config.yaml`. Add/remove entity types and relationship types. The extractor rebuilds the tool schema on each run — no code changes needed.

Three examples:

- **Sales calls** (default): company, person, software, competitor, pain_point, service, vertical
- **Support tickets**: customer, agent, product_area, error_code, resolution, feature_request
- **User interviews**: user, workflow, tool, pain_point, workaround, desired_outcome

## Known limits

- Single-writer SQLite. Fine for up to ~10K sources. Move to Postgres past that.
- Extraction quality depends on transcript quality. Garbage in, garbage out — clean your sources first.
- The `ask()` method is SELECT-only by construction, but always review generated SQL before trusting the output.
- No embeddings. This is a **typed graph**, not vector RAG. Combine with LightRAG if you need semantic retrieval too.

## License

MIT. Build whatever you want with it.
