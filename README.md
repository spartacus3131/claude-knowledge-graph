# claude-knowledge-graph

A minimal, domain-agnostic knowledge graph template built with Claude `tool_use` and SQLite.

Extracts typed entities and typed relationships from unstructured text — sales calls, support tickets, user interviews, podcast transcripts, research notes — and cross-references them against outcomes so you can answer questions like:

- *Which pain points appear most in deals we lost?*
- *Which tools does every won deal have in common?*
- *Who referred the last 10 customers we closed?*

## Five files

| File | Purpose |
|---|---|
| `schema.sql` | Sources, entities, aliases, mentions, typed relationships |
| `config.example.yaml` | Entity types + relationship types for your domain (swap this to change domain) |
| `extractor.py` | Claude `tool_use` extractor with canonical-name injection |
| `query.py` | 10 query methods + natural-language-to-SQL via `ask()` |
| `SETUP.md` | 10-minute walkthrough |

## Quick start

```bash
git clone https://github.com/spartacus3131/claude-knowledge-graph.git
cd claude-knowledge-graph
pip install anthropic pyyaml
cp config.example.yaml config.yaml
export ANTHROPIC_API_KEY=sk-ant-...
sqlite3 kg.db < schema.sql
# load some rows into `sources`, then:
python extractor.py
python query.py ask "Which pain points appear most in deals we lost?"
```

Full walkthrough in [SETUP.md](./SETUP.md).

## The one trick that matters

Before every extraction, the top N most-mentioned entities are injected into the system prompt. Claude sees canonical names already exist and reuses them instead of emitting "QB," "QBO," and "QuickBooks Online" as three separate nodes.

Skip this and your graph fills with near-duplicates that make every query unreliable.

## When to use this (and when not to)

**Use this if** you need to correlate what's in your documents with outcomes — which tools map to won deals, which pain points keep stalling deals, which people show up across conversations.

**Use LightRAG / vector RAG instead if** you just need semantic retrieval across a document corpus and don't care about typed relationships or outcome correlation.

**Use both if** you have 500+ documents and also want cross-document relationship discovery.

## License

MIT.
