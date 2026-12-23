# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **`ai-setup-cleanup`** — mirror → audit → improve. Two mirror prompts run byte-for-byte (hash-pinned in code
  and tests); the audit lists everything a session reads, runs per unit over a frozen copy, finds conflicts per
  entry point (session, agent, skill), and only binds an "official audit" label to one atomic finding at the
  item's exact place. Every source sentence must say where it went; new text must be sourced; additions need a
  dated user message and separate approval. Any gap makes the run `partial`, and a partial run never writes.
  Backup restores only what it backed up. `ledger.py account` gives every finding a fate; leaving one unproposed is
  allowed only for a real block (the audit said keep, the place is outside the copy, another tool owns it) — priority,
  volume and "next round" are refused, and a meaning only a person can settle goes to the approval question.
  Evaluated in five paid runs on one pre-cleanup copy (evals/README.md shape). The last found 15 of 15 known
  problems, fully fixed 9 and partly fixed 3, and the rewritten lines made no new conflicts; the refusal of
  deferral was confirmed in that run. Not fixed in that run: marking main-session rules so subagents do not
  inherit them, two competing defaults for verification size, and promoting project memories to global.

### Changed

- **`orchestration-loop` — keep the owner, not the process.** The acceptance period (Phase 3)
  no longer keeps worker sessions alive until the user accepts the run. What is preserved is
  the return path: worktree, branch, conversation id, and the ownership-ledger row (which now
  records the conversation id). Worker sessions stop after merge, verifier sessions stop when
  their queue is empty, and a re-reported issue restarts a session in the preserved worktree.
  Sizing gains a live-session cap derived from free memory (about 0.5–0.7 GB per session,
  counted from real processes), with scale-up gated on OS memory pressure rather than swap
  usage. Trigger: an idle acceptance period held 16 sessions for 18+ hours on an 18 GB machine,
  saturating swap until another session's test run could not finish. Not yet evaluated
  against the previous snapshot; evaluate before tagging.

### Fixed

- **Licenses travel with each skill.** The full license texts moved from the root
  `THIRD_PARTY_LICENSES.md` into `skills/design-variant-rounds/LICENSES.md` and
  `skills/orca-handoff/LICENSES.md` (each also carries this repository's MIT text); the root
  file is now an index. A skill is installed and redistributed as one folder (`npx skills add`,
  internal skill libraries), and the folder alone carried no Apache-2.0/MIT text.
  `scripts/validate.py` now checks each `NOTICE.md` against the `LICENSES.md` beside it.
- **`design-variant-rounds` — gstack attribution.** `round-rules.md` cites the gstack
  `design-shotgun` anti-convergence directive, but the source had no owner/commit, so the
  validator skipped it and no MIT text was shipped. Now pinned as `garrytan/gstack@0d1bd56`
  with its license. The other "see repo LICENSE" rows in `NOTICE.md` name the license.
- **`design-variant-rounds` — detector path.** The worker self-check and coordinator machine
  check ran `node scripts/detect.mjs`, a path relative to the skill folder, while workers run
  in the stage. They now use `<skill>/scripts/detect.mjs`, which the coordinator expands to the
  absolute path in the task spec.
- **`design-variant-rounds` — compare page.** `?v=` is accepted only when it names a slot in
  `SLOTS`; any other value (an external URL) falls back to the first slot.

## [0.1.4] - 2026-09-03

### Changed

- **`orca-handoff` — extract, don't invoke.** The handoff-document rules that were read from
  a Claude-Code-specific path (`~/.claude/skills/handoff/SKILL.md`, mattpocock/skills) are now
  vendored as `references/handoff-doc.md` with a `NOTICE.md` (MIT, pinned to `6654f6b`). The
  file also owns the ten required slots, the "no conversation references" rule, and the
  cold-reader check that previously lived in `orchestration-loop` §7; that section now points
  here. The skill stays Orca-only by decision: outside Orca the environment layer collapses to
  "write a document and let a human open the session", which is what `handoff` already does.
  Routing ground check after the change: 7/7 (fresh agent reading only the skill files).
- **`socratic` — usable from other agents and in English.** The intake table accepts material
  without line numbers (wiki pages, tickets, chat threads: size and read range in sections or
  messages), and the description carries English triggers plus explicit non-triggers
  (summaries, translations, single-fact lookups). Trigger measured with 12 queries against
  `claude -p`: fires 6/6, false triggers 0/6 (one run per query, Sonnet 5).

### Added

- `evals/README.md` for `orca-handoff` (routing ×5, worktree choice, unsubmitted prompt,
  document slots) and `socratic` (truncated material, self-decoding invariant, decision
  hand-back, deep-dive return, trigger). Concrete sets stay author-local.

## [0.1.3] - 2026-09-03

### Removed

- **Author-local content that had leaked into the published skill.** The concrete eval set
  (`evals/evals.json`, bound to the author's local stage paths and internal product scenarios)
  and the original compare template (which still carried a product-specific title and hint)
  are gone. `evals/README.md` now documents the scenario shape only; the compare template is a
  generic `SLOTS`/`HINT` scaffold. `orca-handoff`'s working plan was dropped and its design note
  scrubbed of internal ticket ids and repository paths.

### Added

- `scripts/validate.py` now fails on absolute home paths, e-mail addresses, and ticket-shaped
  identifiers anywhere under `skills/`, plus any tokens listed in the untracked
  `scripts/private-tokens.local`. CI runs it.

### Changed

- **History rewritten.** Tags `v0.1.0`–`v0.1.2` pointed at commits containing the removed
  content and were withdrawn; `v0.1.3` is the first tag on the clean history. Earlier entries
  below are kept as a record of what changed, not as reachable tags.
- `design-variant-rounds` description: "portal deploy" (a house term) → "deploy".

## [0.1.2] - 2026-09-03

### Changed

- **`design-variant-rounds` — trigger description narrowed.** It now fires on the intent
  "two or more candidates to compare across rounds", not on the word "시안" (mockup). Single-mockup
  requests (edit, implement, deploy to the portal, check against a PRD, move to `_drafts/`, slice)
  are named as out of scope. Measured with 22 realistic queries against `claude -p`: false triggers
  1/12 → 0/12, true triggers 8/10 → 10/10 (single run per query).
- **Harness adapter selection is now an observable rule**: user override → `orca` binary answering
  `orca orchestration --help` → Agent + follow-up messaging tools → generic.

## [0.1.1] - 2026-09-03

### Added

- Repository scaffolding in the docsherpa/superpowers mold: English README with badges,
  `CONTRIBUTING.md`, `AGENTS.md` entry router (`CLAUDE.md` delegates to it),
  `PROVENANCE.md`, issue templates, and a CI workflow.
- `scripts/validate.py` — stdlib-only checks run locally and in CI: SKILL.md frontmatter
  (name matches folder, description present, ≤ 1024 chars), every `references/*.md` a
  SKILL.md mentions exists, every source in a skill's `NOTICE.md` has its license text in
  `THIRD_PARTY_LICENSES.md`, and a smoke test of the vendored detector on a fixture.

### Changed

- `plugin.json` / `marketplace.json` author metadata now carries the author's name and
  GitHub handle.

## [0.1.0] - 2026-09-03

### Added

- **`design-variant-rounds`** — parallel design-variant rounds with four round engines
  (diverge / feedback / converge / detail). Rewritten from a private skill after
  measuring why rounds after the first degraded (variant code similarity 0.12 → 0.74 as
  copies and pixel gates accumulated). Ships nine vendored references with provenance,
  impeccable's deterministic detector, three harness adapters (Orca, Claude Code, generic),
  and `evals/` with three coordinator-decision scenarios. Baseline (previous skill) 4/18,
  this version 18/18, re-run after the harness split 18/18.
- **`socratic`** — teach → quiz → grade → re-ask dialogue for ambiguous material.
- **`orchestration-loop`** — sizing, assembly, and verification of an Orca worker loop.
- **`orca-handoff`** — ownership-transfer handoff to another agent or worktree.
- MIT license; `THIRD_PARTY_LICENSES.md` with the Apache-2.0 and MIT texts of every
  vendored source.
