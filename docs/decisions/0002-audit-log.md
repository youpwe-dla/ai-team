# 0002: Audit log format

**Status:** accepted (2026-12-02)
**Date:** 2026-12-02

## Context
Every request should leave a record: which agent handled it, which model ran, whether
the call left my network, how long it took and how many model calls it cost. The record
is how I prove the privacy rule held, debug wrong routing, and later measure cost.

## Options
| Option | Pessimistic | Optimistic | Realistic |
|---|---|---|---|
| A. JSON Lines file | Slow to search after thousands of lines | 20 minutes to build, easy to read | Fine through v1 |
| B. SQLite table | An hour more work; a schema to maintain | Queryable from day one | Pays off with the Week 8 dashboards |
| C. Both: JSON Lines written, SQLite built from it | Two formats to keep in step | Simple, crash-safe writes and SQL queries | The common production pattern |

## Decision
C. Each request appends one line to `data/audit/YYYY-MM.jsonl` (append-only, survives a
crash halfway). `ai-team audit` rebuilds `data/audit/audit.db` from those lines and runs
the queries. The JSON Lines are the source of truth; the database is a disposable index.

## Privacy
- The log keeps a SHA-256 hash and the length of each request, never the text, unless
  `AUDIT_STORE_TEXT=true` is set while debugging. A log of client requests would
  otherwise become a second copy of client data.
- `data/` is git-ignored, so the log never reaches GitHub.
- `ai-team audit` checks the rule against what actually happened: any record with
  client or budget data and `left_network = 1` fails the command (exit code 1).

## Consequences
- `model_requests > 1` shows retries, which answers hypothesis H5 in the latency runbook.
- The same records will feed the Week 8 Grafana dashboards (tokens, latency per agent).
- Two formats to keep in step: the SQLite table is rebuilt from `AuditRecord` fields,
  so adding a field to the model is the only change needed.
