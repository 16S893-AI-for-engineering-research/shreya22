---
name: project-claim-audit
description: Audit scientific and AI-workflow claims in this project's pages, slides, notes, or devlog against actual evidence. Use for presentation fact-checks, overclaiming checks, or claim-to-evidence reviews; not for a literature search, implementation, or an interactive design interview.
license: Apache-2.0; see ../../../docs/skills/LICENSE.research-paper-lifecycle.txt
compatibility: Readable local project artifacts; no extra packages, services, or agent CLIs required.
---

# Project claim-to-evidence audit

Modified project-specific adaptation of Shaishav Maisuria's `verify-claims`.
Upstream copyright 2026 Shaishav Maisuria. Source pin, modification notes, and
NOTICE: [attribution](../../../docs/skills/README.md).

## Purpose and boundaries

Help Shreya decide what she can defend in a research or AI-learning presentation.
An audit is an evidence assessment, not an oracle for scientific truth. Prefer a
small, traceable correction to a sweeping claim that the project is verified.

- Default to a read-only review and a report in chat. Do not edit pages, slides,
  decisions, tests, or devlog entries unless separately asked. Save a report only
  when requested; agree its path and do not overwrite an existing report silently.
- Do not launch subagents, install packages, use paid services, fetch proprietary
  data, or run long pipelines as part of the default review. Ask before expanding
  scope. Reading local data into this assistant is not guaranteed local processing.
- Never write the author's personal reflections or invent intentions, experiments,
  measurements, costs, citations, or test results.

## 1. Bound the review and refresh context

Use the user's specified material. If none is named, ask which page, slides, or
claims to audit; do not scan the whole repository by default. Offer a first pass
of at most 10 consequential claims. State the chosen scope and exclusions.

From the repository root, read `AGENTS.md`, `CONTEXT.md`, the index of `docs/adr/`,
and records relevant to these claims, including amendments. Distinguish accepted
intent, proposed choices, implemented behavior, and measured outputs. A decision
record is not evidence that implementation is complete. Capture the Git revision
and whether relevant material has local changes when available.

Use project pages for what is being claimed, code for implemented behavior, and
outputs/logs for measured results. Do not assume an older devlog or this skill's
examples describe today's implementation.

## 2. Extract consequential claims

Read the actual HTML, Markdown, JSON, or slide content; quote each claim and give
its file plus line range, slide number, or JSON entry date/title and field. If a
format cannot be inspected, report the missing input instead of guessing.

Prioritize headline conclusions, numerical comparisons, causality, novelty,
completion/reproduction assertions, and statements about intentional AI use.
Split compound statements into independently checkable claims. Manual inspection
is appropriate for this small scope; a keyword scan is only a candidate finder,
not proof that every claim was found.

For AI-process claims, distinguish:
- **Author testimony:** `yourNotes` or an explicit user statement supports a
  reported experience or intention, not necessarily a measured performance gain.
- **Agent account:** `agentLog` is a lead to investigate, not independent proof.
- **Artifact evidence:** commands, diffs, test transcripts, output manifests,
  task records, or billing records can support narrowly defined observations.

Do not silently resolve disagreements between author testimony and an agent's
account in favor of either. Show the conflict and ask only if needed.

## 3. Match the claim to the right evidence

For each claim, inspect the supporting artifact rather than merely linking it.
Record its locator, relevant value/excerpt, date or revision where available,
and whether the evidence is historical or freshly checked.

| Claim class | Required checks |
|---|---|
| Numerical comparison | Same scenario, period, geography, units, denominator, coverage, and parameters. Recompute simple arithmetic when feasible; state rounding and tolerance. Never loosen a tolerance to make agreement pass. |
| Software status | Identify the tested revision, command, environment, skips and failures. Historical logs support a historical statement; claim current passing status only after a fresh relevant run. Tests do not establish model validity. |
| Scientific result | Distinguish fuel, emissions, population-proximity proxy, exposure, and health burden. Check the actual metric and method, not its label alone. |
| Explanation or causality | Separate an accounting identity, a plausible explanation, and a tested mechanism. Ask what independent control could distinguish alternatives. |
| Reproduction or novelty | Separate redrawing aggregates, arithmetic consistency, rerunning a model, and independent validation. A DOI's existence does not verify the cited claim. |
| AI use or efficiency | Identify who proposed, chose, implemented, and verified the work. A commit author or agent narrative alone cannot establish human intention. Cost/time improvements need a comparable baseline and complete accounting, including subagents. |

Project-specific pitfalls to check when applicable:
- DB1B O–D demand is not T-100 segment traffic; sample expansion must occur once.
- Passengers, passenger-legs, flights, and fractional flight equivalents differ.
- Aircraft coverage, proxy mappings, payload/range assumptions, hub rules, and
  load factors can change a network comparison. Check the current model and ADRs.
- Observed nonstop service is not itself a physical range-feasibility test.
- A population-proximity proxy is not atmospheric exposure or health burden.
- A hybrid rule may be permitted by later decisions; do not reject it using an
  older binary-comparison record without reading amendments.
- Installing a skill, passing tests, or using multiple agents does not demonstrate
  that the skill improved correctness, saved money, or increased understanding.

## 4. Report and let the author decide

Use these statuses with respect to the inspected evidence, not absolute truth:
- **SUPPORTED:** the evidence supports the exact claim within its stated scope.
- **QUALIFY:** evidence supports only a narrower wording; give that wording.
- **MISMATCH:** the claim conflicts with inspected numbers, behavior, or records.
- **UNVERIFIED:** required evidence is missing, inaccessible, or was not checked.

A missing artifact does not prove a claim false. An author's acceptance of a
limitation does not convert an unverified claim to supported.

Return:
1. Scope, revision/freshness, and counts by status.
2. A compact table: `ID | exact claim + location | inspected evidence + locator |
   status | consequence / suggested wording or smallest next check`.
3. At most three priority decisions for the author, and checks not performed.

Suggest supporting, narrowing, or removing claims; do not change the underlying
numbers to match preferred prose. Present proposed wording as a proposal, not as
an edit already made. Stop after the scoped pass. Recheck only changed claims
when asked; no automatic improvement loop or unrequested full research audit.
