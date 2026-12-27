# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **`ai-setup-detox`** (first published as `mirror-checkup`, then `ai-setup-cleanup`) — AI setup detox: audit instructions, memory and
  skills, change only what the user approves after a backup, and, as a bonus, two mirror prompts (awards, agent
  gallery) run byte-for-byte. The official audit tool covers the files every session reads; the skill's own check
  covers only what it does not see (memory bodies, verification-size conflicts, rules inherited by subagents,
  delegation pressure, every broken link, index bytes). A script picks which memory files the model reads and
  records the rest as unread. Runners start in safe mode with a 5-minute prompt cache and only the tools they need;
  re-audit is one runner over what changed; `steps.py` bundles each stretch of scripted work into one command; the
  mirror does not run until the user sees its estimate. Any gap makes the run
  `partial` (never applied), backups restore only what they backed up and now keep file permissions.
  Sixth paid run on one pre-cleanup copy, mirror included: $7.06 (about $20 before; runner cache writes all 5-minute),
  14 of 15 known problems found by the automatic grader (the 15th was named in other words), 7 fully and 3 partly
  fixed, 16 new conflicts from shortened index descriptions. Below the preset bar ($5 and 15/15). Seventh run (item skeleton, draft rebuilt from items, approvals voided by
  changed items, index meaning check): $5.58, but the draft checks never all passed, so nothing was applied;
  the causes (whole-file items losing their whole-file flag after `fill`, and three others) are in `evals/README.md`.
  Fixed since (not yet re-evaluated): whole-file items stay whole across rebuilds; an official «we keep it» in other words
  («둡니다», «not applied») can be marked keep; `deviation` also clears a cited finding that was not followed; `fill`
  follows a changed «new»; index lines that must shrink go to one rewrite runner through a worksheet and a checked apply;
  `clean` also removes the runners' transcript folders.
  After an independent review (not yet re-evaluated): approve and apply require the checks to have passed for those
  exact items; an answer once used cannot approve other items, and a new message with the same words is a new answer;
  apply writes an approved-only rebuild (so «보류» works), rolls back on any error or interrupt, refuses a changed file
  it would delete, and records what it wrote so restore reverts only those, previewing first and never overwriting
  later edits; a dropped ban sentence and a deleted ban line need their own approval, and «~하지 마라»·«avoid» count as
  negation; copy mode never follows an import outside the copy; account lists summary-section and whole-file findings
  and matches gap rows by full path; rebuilds keep only checked index rewrites, keep edits when they fail, and follow
  a moved «lines».
  After the recheck: copy mode judges every path by its real place (a linked folder inside the copy is not followed;
  real mode treats only top-level linked folders of the config root as config, and apply refuses any write whose real
  place is outside); a rewrite turned into a delete is checked for bans again; holding the index repair keeps the frozen
  index in the approved-only tree; negation is read by stem rules (없습니다, 하지 못한다, 안한다, shouldn't …);
  without a conversation record an answer must carry the items' tag (#6 characters of the checked items); whole-file
  deletes holding a ban line are listed first; an index that only fits under 90 bytes a line asks to merge files instead.
  After the eighth run: a line in the copy is fixed in the copy (a destination outside is a note, not «outside»); a
  question item carries its recommendation and the scope mark cannot be edited away; merges for the index are proposed
  as question items (links re-pointed); a «needs body» file gets a second gap pass with its whole body; the gap check
  also looks at fixed procedures and broad trigger phrases in always-read files; runner caps are 1.3 × the estimate.
  **v1 («light»):** the per-finding ledger, the check hash, the five draft checks and the index rewrite runner are gone
  (scripts 6,599 → 4,009 lines). The conductor writes `items.json` (title, why, effect, tag, exact-text or line
  changes); `steps.py propose` builds the draft, drops index lines of deleted files, lint-checks it against the frozen
  copy and writes one proposal page with ban-line changes (removed, rewritten or added) on top; `steps.py apply --approve 전부|1,3|안 함` refuses
  items changed since that page, rebuilds the approved items alone, backs up (owner-only), writes, and prints the changed
  files and the undo command. Mirror and re-audit are optional, asked once with their estimates (API prices).
  Tenth paid run on the same copy, mirror and re-audit on: real config unchanged, the copy not broken (new lint errors 0,
  broken links 7 → 0), 14 of 15 found, base usage $3.84 ($5.58 with mirror and re-audit), 11 fully and 3 partly fixed.
  After the tenth run (free tests only): text a fix moved or cut is checked for the shapes it left (empty brackets, a
  sentence starting with a particle, an orphaned «How to apply:», a numbered list that skips), counted only where the
  draft has more of them than the frozen copy; a move out of memory deletes the memory file or says why it stays; an
  index still over 80% gets a per-line byte budget for the conductor's rewrite item; conflict items name the side kept
  and the side dropped, the dropped side must be gone, and they are listed on top with ban-line changes; the «needs
  body» re-read is an optional, capped step asked at the start.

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
