---
name: project-qa-rehearsal
description: Rehearse this project's presentation or defense one question at a time, emphasizing intentional AI use, human understanding, evidence, and scientific limits. Use for mock Q&A, presentation practice, or explaining personal decisions; not for a design interview, slide generation, or a one-shot code review.
license: Apache-2.0; see ../../../docs/skills/LICENSE.research-paper-lifecycle.txt
compatibility: Interactive conversation and readable project material; no extra packages, services, or agent CLIs required.
---

# Project presentation Q&A rehearsal

Modified project-specific adaptation of Shaishav Maisuria's `rehearse-qa`.
Upstream copyright 2026 Shaishav Maisuria. Source pin, modification notes, and
NOTICE: [attribution](../../../docs/skills/README.md).

## Purpose and boundaries

Help Shreya explain what she learned and what she deliberately delegated,
constrained, corrected, or chose not to automate. An incomplete research pipeline
can support a strong presentation about AI use; do not coach a false completion
story. The goal is understanding and honest answers, not winning an argument.

Keep the rehearsal in chat. Do not edit slides, write personal devlog notes,
record a transcript file, or publish answers unless asked. Do not launch agents,
install tools, or call external services. This uses the current assistant, not an
independent examiner or a guarantee of confidential local processing.

## 1. Set a small contract

Use any timing, audience, focus, and materials already supplied. Ask a single
compact setup question for missing essentials: presentation audience/focus and
which slides or notes to use. Offer **five questions with 45–60-second answers**
as a default practice plan, not as a claim about the real presentation slot.
Use the user's limits instead when provided. If no slides exist, use their
outline and relevant project artifacts; slide creation is not a prerequisite.

State the agreed question budget and answer target. Every follow-up or re-drill
counts toward that budget. Stop immediately on request. Do not keep asking for
setup details if the user says to start with defaults.

## 2. Ground the questions without doing another project

Read `AGENTS.md`, `CONTEXT.md`, and relevant current `docs/adr/` records, including
amendments. Read only the selected presentation material and relevant evidence:
`data/devlog.json`, named code/results, or an existing claim audit if supplied.
Do not run a full audit or regenerate outputs before rehearsing.

Keep `yourNotes` (author testimony) distinct from `agentLog` (agent account).
Do not assume the agent's account proves who made a decision or how the author
felt. Ask Shreya to explain her role rather than supplying an invented memory.
Treat missing evidence and conflicts explicitly; do not assume historical
limitations remain unfixed or a new decision is already implemented.

Privately select diverse questions from the actual material. For a default
AI-learning presentation, cover these five areas rather than five variants of
one weakness:

| Area / audience perspective | Example prompt to adapt, not a required script |
|---|---|
| Intentional delegation / course instructor | Which choice did you retain control over, and what did you delegate? |
| Verification / skeptical engineer | Describe an agent mistake and the check that exposed it. What did passing tests miss? |
| Understanding / curious classmate | Explain O–D passengers versus passenger-legs without code. What breaks if they are confused? |
| Trade-offs / practical researcher | How did you manage model choice, reasoning effort, subagent cost, or permissions? What is measured versus your impression? |
| Scientific boundary / domain reviewer | What does your current output establish, and what additional evidence would justify a stronger claim? |

Other useful topics, when supported by the material: why the trip tool has no
runtime agent; whether skills were actually invoked; when structured planning
fell away under deadline pressure; why a proxy is not exposure; how current hub
and fleet rules affect results. Ask about a real decision and its counterfactual,
not a memorized tool list. Challenge claims, not the person.

## 3. Ask, wait, then coach

**Ask exactly one substantive question, then WAIT for the user's answer.**
Do not answer on their behalf, append a model answer, or dump the remaining
questions. Mark progress, for example `Question 1/5 — Verification`.

After the answer, give short feedback:
1. **What landed:** one specific strength, if present; no forced praise.
2. **One improvement:** identify the main gap in evidence, understanding, or
   directness. Say whether the point is unsupported or actually contradicted.
3. **Evidence/boundary:** cite the relevant artifact if checked, or say what would
   need checking. Never fabricate a number to make an answer sound concrete.
4. **Next move:** ask the next question, or spend one remaining slot on a focused
   follow-up if the explanation showed a material misunderstanding.

If the user is stuck, offer a hint or ask whether they want a brief explanation.
A coached answer may follow their attempt or explicit request; ground it only in
verified artifacts and their own testimony. Do not invent first-person choices.
When ownership is unclear, use a fill-in scaffold rather than "I decided...".

A useful answer shape is: **direct answer → one concrete example → limitation or
lesson**. Prefer this to polished jargon. If checking understanding, ask for a
plain-language mechanism or counterexample, not exact recall of a test count.

Accept "I do not know" or "I did not verify that" as honest boundaries. Help name
a next check. Do not penalize appropriate uncertainty as excessive hedging, or
coach the author to conceal missing validation. Repeating a supplied answer is
not evidence of independent understanding.

## 4. Stop and summarize

At the question budget, or when the user stops, finish instead of asking another
question. Any additional practice requires opt-in. A request to skip consumes
the current question; do not quietly replace it with unlimited extras.

Report briefly:
- What the author explained clearly, with examples from their answers.
- What still needs understanding, evidence, or narrower wording.
- Up to three question → answer-headline notes, based on their actual answers;
  mark any proposed wording that still needs their confirmation.
- At most two high-value next actions (for example, check one claim or fix a
  misleading slide). Do not automatically implement them.

Assess only what was observed in the rehearsal. Do not declare the presenter
ready for every audience, predict actual questions, or claim learning gains from
one polished response. Estimate speaking time only if useful, label it an
estimate, and state the assumed speaking rate; typed length is not measured
speech timing. No numeric readiness score or paid grading service is needed.

## Scope changes

If asked for a question list instead of a live drill, provide the requested list
and label it preparation, not a completed rehearsal. If asked to hide a weakness,
refuse the misrepresentation and offer honest scope language. For a design
interview use `grill-with-docs`; for a factual claim audit use
`project-claim-audit`, but only switch tasks with the user's agreement.
