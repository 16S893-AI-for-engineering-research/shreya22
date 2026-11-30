---
name: project-quiz
description: Quiz Shreya on her own understanding of this project's model, code, data, decisions, and results, one question at a time, with a fixed source-cited answer key. Use for "quiz me", "test my understanding", or checking she can explain agent-built work; not for presentation delivery practice, a claim audit, or a design interview.
license: MIT; see ../../../docs/skills/README.md for upstream notices
compatibility: Readable local project files; no extra packages, services, scripts, or agent CLIs required.
---

# Project understanding quiz

Modified project-specific adaptation of the MIT-licensed `quiz-me` skills by
kanciak0, Marnick van der Arend, and kajarenc. Source pins, licenses, and
changes: [attribution](../../../docs/skills/README.md).

## Purpose and boundaries

Find gaps between what Shreya believes about this project and what its files
actually say. Much of the implementation was agent-built, so the quiz checks
whether she can explain the work, not whether the work is correct.

- Default to a chat quiz. Do not write files, logs, HTML pages, or devlog notes
  unless asked.
- Read-only: no edits, installs, subagents, external services, or long model runs.
- **Understanding is not verification.** A perfect score says nothing about
  whether the model or its results are right. Say this once at the end.
- For presentation delivery practice use `project-qa-rehearsal`; for checking
  public claims use `project-claim-audit`. Switch only if the user agrees.

## 1. Resolve the target

Use what the user named: a topic (e.g. "passenger-legs", "hub rule"), a file or
folder, a decision record, a backlog task, a result figure, a commit or branch.
With no target, ask one short question offering two or three likely targets,
such as current decision records, the routing and fleet model, or the newest
result figures.

Default 5 questions. `quick` = 3; `deep` = up to 8. The user's number wins.

## 2. Read the work first

Never write a question from memory, a summary, a devlog, or an agent report.
Read the actual files now:

- `AGENTS.md`, `CONTEXT.md`, and relevant `docs/adr/` records, including later
  amendments and their status (proposed vs accepted).
- The code, tests, and data or output files the target relies on, plus the code
  paths those call. A record of intent is not proof of implementation.
- For results, the actual output file and its configuration (manifest, run
  parameters). Note whether an output is committed, on a branch, or temporary.
- For backlog tasks, the task file and whether its work reached `main`
  (`git merge-base --is-ancestor`). "Done" on a task is a claim to check.

Note the Git revision used. Files are the source of truth for behavior; records
and the user's own words are the source for intent.

## 3. Choose questions by consequence

Rank candidates by how much would go wrong later if Shreya's belief were wrong:
in her presentation, her next modeling decision, or her interpretation of a
number. Drop trivia (names, line numbers, exact constants she would look up).

Draw, in order, from:

1. **Choices over rejected alternatives.** At least one question per quiz asks
   why a decision beat a recorded alternative (e.g. origin's aircraft mix vs
   smallest feasible aircraft; observed vs constructed point-to-point; nearest
   hub vs other rules). Use only alternatives in records or code; label any
   alternative you add yourself as your own.
2. **Agent-made assumptions.** Defaults an agent picked and flagged, such as
   reserve fuel, a demand floor, an emissions split, a load-factor floor.
3. **Hidden meaning.** Units and scaling (DB1B ×10 applied once), passengers vs
   passenger-legs vs flights, what a field name really means, what a proxy
   does not measure.
4. **Predict.** What changes if an input or assumption changes (another hub, a
   higher load factor, aircraft size responding to demand).
5. **Verification.** What a test, check, or sensitivity run actually showed,
   and what it did not.

Tag each question `[recall]`, `[predict]`, or `[judgement]`; mix at least two
types. Ask one thing per question, in under about 50 words.

## 4. Fix the key before asking

Privately write, for each question: the expected answer (2–4 sentences), its
source (`path:line`, record title, or output file and field), and what a wrong
belief would risk. Do not change the key after seeing the answer unless the
source shows the key was wrong.

**Never build a question on a fact you did not read.** If something cannot be
checked (for example, what the adjoint sensitivities represent, still
unconfirmed), do not quiz it as fact; it may only appear as "what is still
unknown and how would you find out?"

Before question 1, say in one line what was read and at which revision.

## 5. Run the quiz

Show a short topic map, without answers, and update it above each question:

```
PROJECT QUIZ · <target> · revision <short hash>
 ✓ 1. <topic>   ◐ 2. <topic>   ▶ 3. <topic>   ○ 4. <topic>   ○ 5. <topic>
 ✓ correct  ◐ partial  ✗ missed  ▶ now  ○ to come
```

Ask **exactly one question, then stop and wait.** No multiple choice unless the
user asks (`mc`); no hints unless asked (`hint`), one at a time, never the
answer. Optionally ask for confidence (low / medium / high) with the answer.

After each answer:

1. **Verdict:** correct, partial, or missed. Partial is not a generous correct;
   name the missing half. Confident and wrong is said plainly.
2. **Key:** the answer and its source, for correct answers too.
3. **Risk:** one line on what the wrong belief would affect, if it was wrong.
4. Then ask the next question, or offer to explain if the user asks.

"I don't know" is an honest answer: give the key, mark it a gap, move on.
If Shreya is right and the key was wrong, say so and correct it. If the files
themselves are ambiguous or contradictory, that is a finding about the project,
not her error. After two missed answers, step down to easier questions; after
two sharp ones, move to the hardest trade-off.

## 6. Close with the gaps

At the question budget or when the user stops:

- **Gaps:** wrong or partial beliefs, each with the file to read and what it puts
  at risk.
- **Solid:** what she explained clearly, with an example from her answers.
- **Unsettled:** anything the files could not answer; these are documentation
  or decision gaps.
- **Smallest next action** that closes the biggest gap.
- One line: understanding is not verification.

Report the score only after the gaps. Do not grade the person, predict real
exam or presentation questions, or claim learning from one quiz.

## Retest

If the user asks to retest, use gaps from this conversation and write fresh
questions on the same beliefs, in different wording. Without earlier gaps, say
so and offer a target.
