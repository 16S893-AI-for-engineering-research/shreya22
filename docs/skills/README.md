# Presentation, evidence-review, and quiz skills

Three small, project-local adaptations. These are instructions for the current
agent, not new agents, a scientific validator, or evidence that AI performance
has improved. No upstream scripts, dependencies, paid services, automatic
subagents, or hidden memory directories are installed.

## Use in Pi

Run `/reload` in an existing session (or start a new session), then:

```text
/skill:project-claim-audit Audit up to 10 consequential claims in project-pod-clinic.html. Report only; distinguish current evidence from historical logs.

/skill:project-qa-rehearsal Help me practice my 16.S893 presentation about intentional AI use. Use my devlog and project outline, ask five questions one at a time, and wait for my answers.

/skill:project-quiz Quiz me on the routing and fleet decision records and the code that implements them.
```

- [Project claim audit](../../.pi/skills/project-claim-audit/SKILL.md) reviews
  research and AI-workflow claims in HTML, JSON, Markdown, or readable slides.
  It reports a source-linked evidence matrix and leaves author decisions intact.
- [Project Q&A rehearsal](../../.pi/skills/project-qa-rehearsal/SKILL.md) tests
  explanations and evidence with a bounded, interactive drill, not a generated
  script pretending to be the author's experience.
- [Project quiz](../../.pi/skills/project-quiz/SKILL.md) checks Shreya's own
  understanding of agent-built model code, data, decisions, and results. It
  fixes a source-cited answer key before each question, asks one at a time, and
  ends with a gap list. It tests understanding, not correctness.

All three consult the current glossary and relevant amended decision records. Neither
embeds old test counts or assumes previously documented bugs remain present.
Their default output is chat only. No personal reflection or public page is
changed by invoking either skill.

## Sources, pin, and license

Adapted from **research-paper-lifecycle-skills**, by **Shaishav Maisuria**, at
commit `cf30d6452cc6fd0570dd760eb65696f4a3485398`:

- [`verify-claims/SKILL.md`](https://github.com/ShaishavMaisuria/research-paper-lifecycle-skills/blob/cf30d6452cc6fd0570dd760eb65696f4a3485398/skills/verify-claims/SKILL.md)
- [`rehearse-qa/SKILL.md`](https://github.com/ShaishavMaisuria/research-paper-lifecycle-skills/blob/cf30d6452cc6fd0570dd760eb65696f4a3485398/skills/rehearse-qa/SKILL.md)

Upstream **Copyright 2026 Shaishav Maisuria**. These adaptations are distributed
under Apache-2.0. The full upstream
[license](LICENSE.research-paper-lifecycle.txt) and
[NOTICE](NOTICE.research-paper-lifecycle.txt) are preserved alongside this file.
The root repository license and canonical classroom skills are not changed.

### Modifications for this project

| Upstream workflow | Project adaptation |
|---|---|
| LaTeX candidate extraction and paper workspace | Small manually inspected scope across existing site/devlog/slides; exact locators; no new parser or automatic files. |
| Paper claims | Also audits AI-use claims, human ownership, historical test evidence, cost accounting, and differences between agent logs and author testimony. |
| Paper evidence statuses | Four explicit statuses; missing evidence remains unverified, not automatically false. Narrow wording is proposed for author approval. |
| Conference/venue Q&A and transcript grading scripts | Course-presentation focus, five-question default, every follow-up counts, no invented venue timing or quantitative readiness score. |
| Broad audience personas and repeated drills | Grounded questions about delegation, verification, understanding, trade-offs, and scientific limits; stop at the agreed budget. |
| Shared paper-memory and sibling-skill dependencies | Existing `CONTEXT.md`, `docs/adr/`, and requested artifacts; no automatic skill chains or persistent personal profiling. |

This is a deliberate adaptation, not a verbatim upstream installation. No
upstream effectiveness or compatibility claim is inherited.

### Project quiz sources

`project-quiz` adapts three MIT-licensed `quiz-me` skills, pinned at:

| Source | Commit | Ideas used |
|---|---|---|
| [kanciak0/claude-skills `quiz-me`](https://github.com/kanciak0/claude-skills/blob/ec824435511d4e2de2cae8ec8a288023e95ac38f/skills/quiz-me/SKILL.md), Copyright 2026 kanciak0 | `ec824435511d4e2de2cae8ec8a288023e95ac38f` | Read the work first; rank by consequence; recall / predict / judgement types; honest marks with sources; close with gaps, not score. |
| [marnickvda/know-it-all `quiz-me`](https://github.com/marnickvda/know-it-all/blob/68a58c77aa2fce9739415a4885bbd101289e11af/skills/quiz-me/SKILL.md), Copyright 2026 Marnick van der Arend | `68a58c77aa2fce9739415a4885bbd101289e11af` | One question at a time; at least one "why this over the rejected alternative"; never quiz an unchecked fact; topic progress map; optional confidence. |
| [kajarenc/quiz-me](https://github.com/kajarenc/quiz-me/blob/8ae0f25845c53f124604218b6d404d699bec8f6f/SKILL.md), Copyright 2026 kajarenc | `8ae0f25845c53f124604218b6d404d699bec8f6f` | Fix the answer key and source before asking; "understanding is not verification"; free-text answers; ambiguity in the material is a finding. |

Licenses: [kanciak0](LICENSE.kanciak0-quiz-me.txt),
[Marnick van der Arend](LICENSE.marnickvda-quiz-me.txt),
[kajarenc](LICENSE.kajarenc-quiz-me.txt) (which also carries kanciak0's notice).

Changes for this project: targets project decision records, model code, data,
result files, and backlog tasks instead of code diffs and pull requests; checks
whether "Done" tasks reached `main`; project-specific question sources (units
and scaling, passengers vs passenger-legs, proxies, agent-chosen defaults);
chat only, with no HTML page builder, Python script, `gh` commands, profiles, or
persistent log; no Claude-specific paths or tool permissions.

## Validation and future evaluation

[Evaluation cases](evaluation.md) provide small synthetic challenges and expected
behaviors. They are a test plan, not a record of successful model runs.
Structural checks (frontmatter, links, attribution) do not establish behavioral
reliability. Check Pi discovery with `/reload`; inspect any startup diagnostics.
For an actual effectiveness comparison, use fresh sessions with the same model,
reasoning level, tools, input, and budget, and record errors caught, false alarms,
source quality, cost, and stopping behavior with and without the skill.
