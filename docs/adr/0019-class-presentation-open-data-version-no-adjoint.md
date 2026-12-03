# Class presentation: open-data version, proxy as final air-quality axis, AI-assisted network side shown

Status: accepted (headline wording and page structure still open; see below)

**Audience and purpose.** The website's primary reader for the class
deliverable is the 16.S893 instructor. The site tells two stories: how the
research was done, and what the results are. The author has prior expertise on
the air-quality/climate side and none on the network-analysis and demand side,
as stated in class. The site must therefore show specifically how AI was used
to do the network and demand part of the project, not only that AI was used.

**Scope of the class version.** The class deliverable is the version of the
project that can be done with open data. A full version using proprietary data
is future work outside this class. This is consistent with `0004` (published
results on open data only) but changes its expectation: the GEOS-Chem adjoint
is not connected for this class. The interim proxy of `0013` is therefore the
air-quality axis of the class deliverable, still labelled as a proxy and never
as exposure or health burden. `0013`'s rule that the adjoint replaces the proxy
as headline applies to the future full version, not to this deliverable.

**Consequences.** Pages that describe the adjoint/health stage as in progress
must say it is out of scope for the class version, not imminent. The
"novel contribution" of `0004` (applying the established pipeline to network
structure) is presented as designed but not yet completed; what the class
version shows is the network/demand/emissions model and the proxy comparison.

**Headline (accepted).** For the same 2019 Q1 US domestic demand, observed
fleet: point-to-point is lower than hub-and-spoke on both axes at network
level (hub-and-spoke +12.9 % fuel, +37 % near-ground NOx proxy, R = 25 km,
`data/results/totals.csv`). Hub-and-spoke uses less fuel only on long markets
(about 1,500 nm and longer), and a hybrid built on that saves under 1 % fuel
while raising the proxy by about 1 %. There is no network-level trade-off; the
trade-off exists only at market level and is small. Percentages must state
their base (hub-and-spoke relative to point-to-point).

**Origin-band pooling (NW-63), accepted.** No pipeline rerun. ADR 0009 pooling
stays the default and the headline. The committed NW-63 `prior30` variant
(`data/band-edge/results.json`) is shown as a labelled sensitivity: HS/P2P fuel
1.129 -> 1.143, proxy 1.370 -> 1.373, hybrid fuel/proxy vs P2P -0.70 %/+0.99 %
-> -0.28 %/+0.22 %. The page states that the 1,500 nm conditions threshold is
partly an artefact of origin-band pooling (thin business-jet pools) and that the
fix exists but is not adopted. ADR 0009 is not amended.

**Page structure, accepted.** A new Story page is the entry point for the
instructor: question, the author's AQ/climate expertise versus the network and
demand gap, how AI was used, results, limits. Existing pages are linked from it
as evidence.

**AI-use timeline, accepted.** The "how AI was used" part is a timeline of the
moments drawn from the backlog and session logs: decisions made by the author and
built by agents (design interviews -> ADRs, observed vs demand-responsive fleet,
model/agent split), review catches (`--scale 10`, NW-26, NW-56, NW-57, NW-50,
NW-63, NW-27), and the agent's false claim of having edited the proposal
document. Assignment 2 incidents are not part of the timeline.

**Navigation, accepted.** Project sub-nav: Story first, then a Results group
(Interim results, Trip tool) and an Evidence/process group (Proposal,
Background, Methods, Data, Progress, Prototype, Pod clinic). The Reproduce
Paper Result page is removed from the project nav but stays reachable from
somewhere else on the site.

**Timeline entries, accepted.** Each entry: date, who decided / who built,
what happened, what changed as a result. A visual tag distinguishes "I
decided" from "review caught" moments. Tickets and files are described, not
linked.

**Authorship split, accepted.** The agent drafts the factual parts (numbers,
timeline facts, captions, limits) from committed files. The author writes the
parts in her own voice (opening, expertise framing, reasons for decisions,
lessons); the agent leaves marked placeholders for them.

**Story-page figures, accepted in concept.** Three figures, one per headline
claim: network totals (point-to-point lower on both axes), stage-length x demand
heatmap (hub-and-spoke saves fuel only on long markets), airport map (where the
proxy gap comes from). The trip tool is linked, not embedded. Each figure is to
be redrawn so its main point is clear; the full set stays on the results page.

**Proxy-gap split, accepted.** The Story page splits explicitly why the
hub-and-spoke proxy gap (+37 %) exceeds the fuel gap (+13 %), testing three
hypotheses: extra take-off/landing cycles at hubs, hubs in densely populated
areas, and zero weight on cruise. The author could not yet justify the gap; the
split is evidence to be produced, not an asserted explanation.

**Reproduce Paper Result** is linked from the About page under a coursework
list.

**Proxy-gap split, result (observed fleet, R = 25 km).** Exact identity from
committed outputs (`project/scripts/proxy_gap_split.py`,
`data/results/proxy_gap_split.json`): 1.370 = 1.260 passenger-legs x 1.026
near-ground NOx per passenger-leg x 1.059 population weighting; shares of the
log gap 74 % / 8 % / 18 %. Aircraft check: 82 % of segments flown in both
networks have identical LTO NOx per flight; hub-and-spoke's 10 % lower
near-ground NOx per flight comes from its leg mix (hub-spoke legs, smaller
aircraft), not different types on the same legs. The cruise hypothesis is shown
both ways (user choice): stated as untestable inside the proxy, and as a
labelled illustrative counterfactual with an assumed cruise weight w (0 to 1) and
an assumed cruise population (P2P mean near-airport population, or one tenth).
The counterfactual is not a result.

**Story page drafted** as `project-story.html` (agent factual draft, author
placeholders); the top-level Project link points to it. Figures on it are the
current results-page figures, captioned as to be redrawn.

**Later changes (accepted).** Pod clinic is removed from the project nav and,
like Reproduce Paper Result, linked from the About page's coursework list. The
Story page carries no references to decision records, tickets, or repository
paths; it describes decisions in words. The workflow on the Story page includes
the author's `project-claim-audit` and `project-quiz` skills, and the timeline
includes the 23 Nov claim audit (ground-emission placement finding).

**Story page shortened and self-contained (accepted).** The Story page explains
its own terms (the two networks, fixed demand, the proxy with its formula,
species, radius and omissions) so a first-time reader does not need other
pages. It keeps a 5-step workflow, three moments (one per tag) and three
results; detail moves out. The full timeline and a "what changed" list move to
the Progress page. The proxy-gap table, aircraft check and cruise
counterfactual move to a new results section; the NW-63 outcome replaces the
pending note on the results page. Methods, Data, Background and Progress are
updated to the current state (the claim-audit mismatches are corrected); the
Proposal and Prototype pages are kept as historical, with a notice. The proxy
explanation on the Story page is an agent draft for the author to edit.

**Reader-facing pages carry no decision-record or ticket numbers (accepted).**
Decisions are described in words on every site page, in figure text and in the
trip tool's messages; the records themselves stay in `docs/adr/` for future
readers of the repository. The results page drops the sensitivity section (its
finding is one limitation bullet) and the provenance digests, and its author
placeholders are filled with agent-drafted factual text for the author to edit.

**Open (not decided here).** Edits to each figure (after the author reads the
Story page); whether the results-page author placeholders are the author's or
get agent factual drafts.
