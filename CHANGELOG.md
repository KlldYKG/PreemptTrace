# Changelog

All notable changes to PreemptTrace are documented here. Versions follow
Semantic Versioning; see [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md) for the
1.0 compatibility commitment.

## 1.0.0 — 2026-12-29

Stable local release. The core CLI, trace/contract/report/manifest formats and
exit-code semantics are now covered by a written compatibility commitment.

### Added

- `preempttrace probe TRACE --contract CONTRACT --event-id STOP_ID --min-delta-ms N --max-delta-ms N --step-ms N [--format text|json] [--output PATH]`.
  Deterministic schedule-only sweep of one recorded stop across a bounded timing
  grid, with pass/fail runs, occurrence-aware added/resolved violations per
  sample, first failing shift and deterministic JSON output.
- `docs/COMPATIBILITY.md` describing what 1.0 promises and what remains
  implementation detail.

### Changed

- `shift` now revalidates the shifted trace before writing. A shift that breaks
  explicit `stop_ack`/`resume` references or metadata ordering exits 2 and writes
  no trace.
- `verify` now requires the manifest `contract` object to equal the supplied
  `--contract`; missing or mismatched contracts exit 2. Generated manifests
  already embed the contract, so no regeneration is needed unless the contract
  itself changed.
- CI matrix expanded to Python 3.11–3.14 on Windows, Ubuntu and macOS; Python
  3.14 classifier added.
- Packaging metadata updates: stable classifier, project URLs, wheel includes
  the MIT license file, and `pip wheel` builds an installable wheel.
- README, trace format, design notes, roadmap and security policy updated for
  the stable release.

### Evidence boundary

No production trace or live agent replay was added in this release. The only
non-synthetic trace remains the local stdio MCP protocol integration trace with
a deterministic non-LLM client and synthetic read-only workload. It is not
production, third-party vendor or LLM-agent evidence.

## 0.7.0 — 2026-12-29

- Full MCP session conversion with per-message kept/skipped/rejected audit ledger.
- Explicit `read-only-hint` risk policy; conservative high on missing or false hints.
- Rejection reports written when `--conversion-report` is supplied.
- Desensitized 12-message local MCP session added as regression fixture.

## 0.6.0 — 2026-12-27

- Manifest `review` object and `verify --require-reviewed` gate.
- Unreviewed count and per-case `review.status` mismatches.

## 0.5.0 — 2026-12-27

- Corpus manifest schema, `verify` command, contract-expected counts and safe
  relative trace path resolution.

## 0.4.0 — 2026-12-27

- Nested stop/resume state machine with `resume.stop_id` and LIFO default.
- `check --format sarif` (SARIF 2.1.0) output.
- Generator scenarios expanded to 10, including nested clean/violation cases.

## 0.3.0 — 2026-12-27

- Desktop JSONL and MCP JSON-RPC allow-list adapters plus `convert` CLI.
- Shared `validate_events` core validation for adapter outputs.

## 0.2.0 — 2026-12-27

- Explicit `stop_ack.stop_id`, first-event metadata, seeded scenario generator
  and `generate` CLI.

## 0.1.0 — 2026-12-27

- Initial MVP: six temporal rules, evidence, metrics, schedule-only `shift`,
  `diff`, three synthetic traces, strict input errors and offline packaging.
