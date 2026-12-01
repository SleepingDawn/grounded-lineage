# Milestone discovery and audit

Use for a method or concept lineage. Match the search to the user's scope and record the cutoff date, output and unit of change. A change can be a new algorithm, objective, sampling move, data-acquisition procedure, or implementation that enables a materially different result. Record model and data provenance separately when they belong to a different layer of the workflow.

## Discover from three routes

1. **Review references.** Start with reviews from distinct author groups, approaches, or eras. Read the sections describing origins, branching points and remaining limitations. Extract the primary references behind those claims. Keep singular references when a review covers a branch the others omit. Build a branch-by-era grid and note missing cells. Include an older terminology search if a review describes early work under different names.
2. **Primary methods and reuse.** For each serious milestone candidate, read the relevant Methods and Results, plus any supplement, code, or data statement needed to identify the actual workflow. Follow the cited source for the specific component or procedure at least one step backward. If the earlier source attributes the same component to another paper, continue to the first documented change in scope or mark the origin unresolved. For an influence claim, follow a subsequent paper and capture where it actually used or extended the component. Record the action, object and source locator. References and citation counts select candidates; they do not establish reuse by themselves.
3. **Independent recent search.** For each branch, search by what the method lets the author do and by the limitation it addresses. For structural modelling, examples include sampling over barriers, embedding uncertain local environments for labelling, and conditioning generated structures on a spectrum or property. Use recent publication searches beyond the reviews' coverage and cite a journal or preprint record. Run both targeted searches and available forward citation expansion. A recent study can develop a branch despite low citation counts; check what it changed and mark its review and reuse status.

Deduplicate by DOI, then by known journal/preprint pairs and title where needed. Keep discovery provenance for every serious candidate so a later route can be checked without overwriting the first one.

## Decide what belongs in the map

For every proposed milestone, answer three questions with primary evidence.

- **What did the closest prior work do?** Name it and identify the relevant workflow or component.
- **What changed here?** Specify the changed step and give a primary section, figure, equation, supplement, or software release locator.
- **What does the evidence show?** Name the in-scope demonstration and the supported outcome. For claims of influence, give a later primary locator showing use. If prior work or the method change remains unresolved, keep the candidate provisional.

Tag the role in the working ledger. Use a paper's contribution at the layer of the map, even when it also makes other contributions.

| Role | Where to use it |
|---|---|
| Method origin or substantive extension | Confirmed map node if the change and in-scope demonstration are documented. |
| Enabling potential, dataset, or implementation | Map node if this is part of the question and it enables a documented method or capability. Otherwise show its provenance on the relevant node or link. |
| Application or benchmark | Evidence row showing reach, impact or comparison. Promote only a specific qualifying method contribution demonstrated by the paper. |
| Frontier or unresolved candidate | Provisional row or explicitly marked frontier item with source type, evidence, demonstrated scope and unresolved predecessor or uptake if applicable. |

An early paper in a different material, the first paper to reach a given size, a benchmark winner, and a popular software citation may each be useful context. Check how the method changes before promoting any of them. When priorities disagree, compare the publication records and the actual method in both primary papers. Make any "first" claim specific to what the evidence covers.

Use `s` edges only for documented reuse or extension. Name what carried over in the evidence locator or note. For example, using an existing carbon potential in a deposition workflow supports *potential reused*. It does not transfer the creation of the potential or the invention of the deposition protocol to that application.

## Check coverage and false promotion

1. Before testing queries, record an independent reference set drawn from the review references, plus recent primary work selected through an independent route if the reviews end before the frontier. Group it by branch and era. Also record several plausible application or benchmark controls that a title-level search could mistake for methods. Keep controls separate from the recall denominator.
2. In a working table (for example, `data/milestone-audit.md`), track DOI or stable ID, branch/era, discovery routes, retrieval or screening status, role, closest predecessor, method change, primary locator, later use if relevant, and inclusion reason. Mark works seen only in a reference list. A search hit, a screened original, and a validated milestone are different outcomes.
3. Before finalizing, revisit every miss in the reference set and every uncovered branch/era. Follow a targeted primary citation or a function-specific query where it can still resolve the gap. Audit any control that made it to the candidate list and count only verified false promotions. A control never retrieved does not test the curation decision.
4. Report reference-set recovery by route, method-level confirmations, false promotions if tested, and notable misses with their cause. State search scope, cutoff, caps, and unmeasured coverage. Search saturation only describes the measured strategy. If OpenAlex is unavailable, use review references, publisher bibliographies, and scholarly search for forward links. Record the missing network or query metrics and proceed with the documented evidence.

For the frontier, state separately what is newly demonstrated, what has documented downstream reuse and what is a representative application. Keep a preprint's result provisional even when its method is clearly described. Adoption claims need an appropriate denominator and verification that the counted papers actually used the method.

## Worked check from amorphous structure generation

A bounded comparison used the same scope and an independent reference set. Web search alone found AMDEN, a recent conditional generator missed by the review trail. The review trail found FEAR but did not verify the preceding ECMR original. The candidate list also included studies that used existing methods to compare deposition conditions. The checks above change what happens next.

- Reopen the FEAR Methods and follow its predecessor to the ECMR original; record the change in refinement steps before drawing that edge.
- Search the recent frontier for generating disordered structures conditioned on composition, property, or measurement; compare the verified procedures before placing AMDEN or neighbouring work.
- Trace the model and process separately in carbon deposition. Credit the potential source and move a study that only broadens the incident-energy range into the application evidence.

The purpose of the check is to surface misses while there is still time to investigate them and to make the selection reproducible from the evidence.
