# Milestone discovery and audit

Use for a method or concept lineage. Match the search to the user's scope and record the cutoff date, output and unit of change. A change can be a new algorithm, objective, sampling move, data-acquisition procedure, or implementation that enables a materially different result. Record model and data provenance separately when they belong to a different layer of the workflow.

## Discover from three routes

1. **Review references.** Start with reviews from distinct author groups, approaches, or eras. Read the sections describing origins, branching points and remaining limitations. Extract the primary references behind those claims. Keep singular references when a review covers a branch the others omit. Include an older terminology search if a review describes early work under different names.
2. **Primary methods and reuse.** For each serious milestone candidate, read the relevant Methods and Results, plus any supplement, code, or data statement needed to identify the actual workflow. Follow the cited source for the specific component or procedure at least one step backward. If the earlier source attributes the same component to another paper, continue to the first documented change in scope or mark the origin unresolved. For an influence claim, follow a subsequent paper and capture where it actually used or extended the component. Record the action, object and source locator. References and citation counts select candidates; they do not establish reuse by themselves.
3. **Independent recent search.** For each branch, search by what the method lets the author do and by the limitation it addresses. Use recent publication searches beyond the reviews' coverage and cite a journal or preprint record. Run both targeted searches and available forward citation expansion. A recent study can develop a branch despite low citation counts; check what it changed and mark its review and reuse status.

Deduplicate by DOI, then by known journal/preprint pairs and title where needed. Keep discovery provenance for every serious candidate so a later route can be checked without overwriting the first one.

## Plan coverage and revisit gaps

1. **Before widening (steps 4–5),** build a provisional branch-by-era grid from the reviews and primary papers. For each cell, record what part of the method changes, what requirement or failure it addresses, the source and locator, and the route that can cover it. Use both questions when selecting seeds and designing queries. A shared technique can appear in several cells when it solves different problems. Reserve part of the search budget for evidence-backed cells with sparse coverage and for new gaps found during reading. Consolidate the map's displayed lanes after searching.
2. **During primary reading (step 6),** if a paper identifies a method or requirement absent from the grid, add a cell and record the passage and reference. Follow the cited original in the publisher bibliography or citation index, then use that original's forward citations to look for a documented extension or recent work in the same cell. If the reference is to a precursor or overview, follow its specific pointer to the primary study. Record the direction, intermediate works and locators. Treat an indexed citation as a lead until the paper establishes the relationship.
3. **Before curation (steps 6–7),** if a cell still lacks a suitable candidate, try a complementary route within the remaining budget. Find a review or primary seed that addresses the missing requirement, or run a query by the function and limitation described in the source. Prioritize uncovered cells over expanding populated ones. Bound the follow-up by the search and reading budgets, and batch independent routes where possible. Record what the pass found and mark any remaining cells unresolved, with the limiting factor. Aggregate recall or a saturated query does not close an unresolved cell.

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
2. In a working table (for example, `data/milestone-audit.md`), track DOI or stable ID, branch/era, discovery routes, and primary evidence status. Distinguish a bibliography mention, an indexed candidate and a screened original. Record the curation decision separately with the closest predecessor, method change, primary locator, later use if relevant, and reason for the decision.
3. Audit missed reference works by route. For a miss from capped query results, check whether the full query matches the work when restricted to its ID, if the index supports that check. A match points to ranking or the cap. A nonmatch points to search conditions or index coverage. When eligibility cannot be checked, record the cause as unresolved. Revisit the affected cell using the focused search pass. Verify controls against the same curation criteria and report false promotions over the number of controls actually screened. Report controls that were not found, controls found but not screened (including bibliography mentions only), and screened controls with unresolved decisions separately.
4. Report reference-set recovery by route and by branch, method-level confirmations, and remaining gaps. State search scope, cutoff, caps, and unmeasured coverage. Search saturation only describes the measured strategy. If OpenAlex is unavailable, use review references, publisher bibliographies, and scholarly search for forward links. Record the missing network or query metrics and proceed with the documented evidence.

For the frontier, state separately what is newly demonstrated, what has documented downstream reuse and what is a representative application. Keep a preprint's result provisional even when its method is clearly described. Adoption claims need an appropriate denominator and verification that the counted papers actually used the method.

## Optional worked check from amorphous structure generation

A bounded comparison used the same scope and an independent reference set. Web search alone found AMDEN, a recent conditional generator missed by the review trail. The review trail found FEAR but did not verify the preceding ECMR original. The candidate list also included studies that used existing methods to compare deposition conditions. The checks above change what happens next.

- Reopen FEAR's explanation of its predecessor. Its direct methods citation leads to a 2004 precursor. Its reference to a 2009 review leads through the review's bibliography to the 2005 GeSe₂ demonstration. Record both routes and check the change in refinement steps before drawing an edge.
- Search the recent frontier for generating disordered structures conditioned on composition, property, or measurement; compare the verified procedures before placing AMDEN or neighbouring work.
- Trace the model and process separately in carbon deposition. Credit the potential source and move a study that only broadens the incident-energy range into the application evidence.

The purpose of the check is to surface misses while there is still time to investigate them and to make the selection reproducible from the evidence.
