# ALO publication readiness report

**Project:** Adaptive Latency Optimization (ALO)  
**Evidence reviewed:** repository state downloaded on 30 October 2026; the current experiment summary in `README.md`; `ALO_Training_Report.md`; `extension_comparison_summary.md`; training data metadata and implementation files.  
**Purpose:** choose one suitable target and prepare the manuscript only in that publisher's required submission format.

## Executive finding

ALO is a better fit for a web-performance or applied-AI paper than for a pure distributed-computing paper. Its most defensible contribution is a browser-side system that predicts page-load latency before navigation from page-weight and network features, then reports conservative optimisation recommendations. The strongest experimental result is the prediction model: Extra Trees, trained on 967 successful cold-cache baseline runs from 279 websites and evaluated with website-grouped repeated cross-validation, achieved \(R^2=0.748 \pm 0.026\) on log-transformed load time, with mean absolute error 4.5 s and median error 1.6 s. The image-removal result supports a benefit on the simulated Slow 3G profile only; claims for fast networks or for the other optimisation actions must remain qualified.

The four options below are **not Indian journals**. IJNDC is published by Springer Nature (Netherlands), IJ-AI is published by IAES (Indonesia), IJWET by Inderscience (UK), and IEEE is an international professional publisher. Quartiles also vary by database, subject category, and year; the Q2/Q3/Q4 labels supplied in the request must therefore be rechecked in the institution's accepted database on the date of submission.

**Do not submit the same manuscript to more than one venue at once.** Each of the listed publishers requires an original work that is not under concurrent consideration elsewhere.

## Evidence that may be stated in a paper

| Item | Current, supportable statement | Qualification required |
|---|---|---|
| Prediction task | Predict cold-cache page-load time before loading from total bytes, script bytes, image bytes, request count, and simulated network profile. | The model predicts the observed dataset and controlled profiles, not all real-world browsing conditions. |
| Dataset | 967 usable baseline runs from 279 websites; failures and runs outside the stated filter were excluded. | The collection is from one machine and uses Chromium DevTools throttling. |
| Validation | 5-fold, 3-repeat grouped cross-validation by website (15 held-out folds). | Feature/leaf selection used these data; reported model selection performance may be mildly optimistic. |
| Predictor | Extra Trees (300 estimators, minimum leaf size 2) is the deployed predictor. | Do not call it a causal model or a universally accurate latency estimator. |
| Model result | \(R^2=0.748\pm0.026\), mean error 4.5 s, median error 1.6 s. | Use `R²`, not the mojibake `RÂ²` present in the older training report. |
| Network result | The strongest per-profile result is Slow 3G: \(R^2=0.92\), mean error 3.3 s. | Fast 4G is the weakest setting (\(R^2=0.64\), mean error 6.1 s). |
| Image experiment | In 62 adjacent Slow 3G pairs, image-byte-share slope was 0.94 (90% CI 0.88–0.97). | It removes images completely, is an upper bound on optimisation, and Slow 3G timeouts create selection bias. |
| Fast-network image experiment | Fast 4G slope 0.02 (90% CI −0.14 to 0.56); unthrottled slope 0.06 (−0.15 to 0.66). | Neither is distinguishable from zero; do not claim a fast-network saving. |
| Extension comparison | A one-run-per-condition comparison across 25 sites had median 148 ms saving; 15 sites were faster. | It is directional only, not a controlled causal evaluation. |

## Recommended manuscript positioning

### Primary: IJWET (web engineering)

**Proposed title:** *Predicting Web Latency for Adaptive Browser Optimisation*

**Why it fits:** IJWET explicitly covers web-application performance monitoring, evaluation metrics, testing, and web engineering. Centre the manuscript on the complete browser-oriented workflow: Resource Timing-derived page weight, pre-load prediction, calibrated uncertainty, extension integration, and the limits of client-side intervention. Do not market the operating-system tray component as a contribution unless it receives its own evaluation.

**Core contribution claims:**

1. A pre-navigation latency estimator using only page-weight and network features available before or at navigation, explicitly excluding post-load leakage features such as TTFB.
2. Website-grouped evaluation on 279 websites rather than a random split that leaks repeated website observations.
3. A browser integration that obtains resource-weight information and presents prediction ranges and qualified recommendations.
4. A paired, order-aware image experiment that separates fast-network cache/order effects from observed image-removal effects.

**Mandatory IJWET / Inderscience submission format:**

- Submit an anonymised manuscript for double-blind review: no names, affiliations, acknowledgements, biographies, or identifying document metadata in the file.
- Use UK English; Times New Roman 12 pt; single or double spacing is permitted. The publisher expects about 5,000–7,000 words excluding figures, tables, and references.
- Title: concise and without uncommon acronyms. Abstract: factual, precise, fewer than 150 words, no references. Supply 10–15 keyword words or phrases.
- Include title, abstract, body, conflict-of-interest declaration, references/notes, then tables, figure captions, and figures. Put figures at the end rather than inside the text.
- Use Harvard author–date citations and an alphabetical reference list; include DOI where available. Include a conflict declaration even when there is nothing to disclose: “All authors declare that they have no conflicts of interest.”
- If generative AI was used to draft substantive text, include the required declaration in the Declarations section and have the human authors verify every statement.

**Suggested section sequence:** Introduction; Related work; ALO architecture; Data collection and leakage controls; Prediction and uncertainty calibration; Browser integration; Results; Threats to validity; Conclusion; Declarations; References; Tables/Figures.

### Secondary: IAES International Journal of Artificial Intelligence (IJ-AI)

**Proposed title (10 words maximum):** *Web Latency Prediction for Adaptive Optimisation*

**Why it fits:** The Extra Trees prediction and feature-selection work can be framed as an applied machine-learning study. To fit this venue, minimise product/dashboard detail and expand model comparison, statistical protocol, uncertainty calibration, and error analysis.

**Mandatory IJ-AI submission format:**

- Use the official IJ-AI Word or LaTeX template for the initial submission. The journal says a manuscript that does not follow its format will not be processed.
- Maximum title length is 10 words and it must not use an acronym or abbreviation. The self-contained abstract is at most 200 words, has no citations, and must state problem, approach, principal findings, and conclusion.
- Use this structure: Introduction; Proposed Method/Algorithm (optional); Research Method; Results and Discussion; Conclusion.
- The Introduction must supply background, problem, proposed solution, and at least five recent journal references. The full paper normally needs 25–30 references, primarily journal papers, and 10–20% should be recent.
- Number citations in order of appearance using square brackets. Number figures/tables sequentially and cite each in the body. Figure captions go below figures.
- At submission, the journal asks authors to nominate three knowledgeable prospective reviewers. The journal page currently states that it is not accepting submissions; verify this before preparation.

**Suggested section sequence:** Introduction; Proposed ALO predictor; Research method; Results and discussion; Conclusion; Acknowledgements (if applicable); References; Author biographies as required by the current template.

### Tertiary: International Journal of Networked and Distributed Computing (IJNDC)

**Proposed title:** *Network-Aware Page-Load Prediction for Browser Optimisation*

**Why it fits:** It is viable only if the paper foregrounds network-aware performance under constrained links, explicit resource allocation/optimisation decisions, and the design of a distributed measurement-and-feedback system. The present evidence does not evaluate a distributed scheduler, edge/cloud deployment, or multi-client coordination, so do not claim these.

**Mandatory IJNDC / Springer submission format:**

- Submit an original-research article of approximately 6,000–8,000 words including figures and references, with a clear problem, objectives, detailed method/experimental design, results, implications, and future work.
- Provide an editable Word (.docx) or LaTeX source. For Word: normal/plain 10-point Times Roman, automatic page numbering, tab stops for indents, Word tables (not spreadsheets), and Equation Editor/MathType for equations. Use decimal headings with no more than three levels.
- Use a concise title; a 150–250-word abstract without undefined abbreviations or unspecified references; 4–6 indexing keywords.
- Put citations in numbered square brackets and number the reference list consecutively. Include full DOI links whenever available.
- Include the title-page authors, affiliations, corresponding-author email, and ORCID (where available); include an explicit competing-interests statement and a data-availability statement. The submission interface also collects author contributions and competing interests.
- Cite all tables and figures in consecutive numerical order. Place descriptive captions in the manuscript text. Original research articles require a data-availability statement.

**Suggested section sequence:** Introduction; Related work; System design; Experimental methodology; Results; Discussion; Threats to validity; Conclusion; Statements and Declarations; References.

### IEEE: target journal must be selected first

IEEE does not have one universal “IEEE journal format.” A journal must be chosen before final formatting because its scope, double- or single-column template, page limit, open-access model, and required declarations may differ. The closest broad option is an IEEE web, software, network, or intelligent-systems journal; selecting *IEEE Access* merely because it is broad is not a scope decision.

**Generic IEEE journal constraints that can already be applied:**

- Use the exact Word or LaTeX template selected for the chosen journal through IEEE’s Template Selector.
- Use a concise, descriptive title and avoid “new” or “novel.” The abstract must be one self-contained paragraph of up to 250 words: no citations, footnotes, undefined abbreviations, or equations. Supply 3–5 defined keywords.
- Use a conventional sequence: Introduction; Methodology; Results; Discussion; Conclusion; References; Acknowledgment (if any). Report methods in sufficient detail for replication.
- IEEE permits submission to only one publication at a time. Follow the target journal’s “Information for Authors,” not a generic conference template.

**Recommended IEEE title:** *Adaptive Latency Prediction and Browser-Side Optimisation for Web Applications*

## Shared abstract draft (adapt length and terminology for the selected venue)

Web applications experience substantial load-time variation across page weights and network conditions, while many client-side optimisation decisions are made without a pre-load estimate of likely benefit. This study presents Adaptive Latency Optimization, a browser-oriented system that predicts page-load time from total, script, and image bytes, request count, and network profile, then exposes a calibrated prediction range and resource-specific recommendations. A controlled Chromium collection produced 967 successful cold-cache baseline runs from 279 websites under three simulated network profiles. Evaluation used 5-fold cross-validation repeated three times with groups defined by website, preventing observations from the same website from appearing in both training and test folds. The deployed Extra Trees predictor achieved a mean \(R^2\) of 0.748 on log-transformed load time, with 4.5 s mean and 1.6 s median absolute error. A paired, order-aware image-removal study found a measurable association between image share and load-time reduction on the simulated Slow 3G profile, but no statistically distinguishable effect on the two faster profiles. The results support network-aware, uncertainty-qualified guidance rather than universal optimisation claims.

## Required figures and tables

Use only figures that are regenerated from the current 967-run dataset. The existing `reports/fig_*.png` and `reports/results.json` describe an older 71-site dataset and must not be used as results for this manuscript.

| ID | Content | Source / action |
|---|---|---|
| Figure 1 | ALO workflow: collection → page-weight inputs + network profile → predictor + calibrated range → browser recommendation | Redraw from `collect.py`, `api/main.py`, and extension code. |
| Table 1 | Dataset inclusion and network profiles | `README.md`, `collected/runs.csv`, `collect.py`. |
| Table 2 | Grouped-CV performance: median baseline, decision tree, Extra Trees | Re-run `train_new.py` and save its current output. |
| Table 3 | Extra Trees performance by network profile | Current values documented in `README.md`; re-run before submission. |
| Figure 2 | Held-out predicted versus actual load time, split by profile | Regenerate from cross-fitted predictions; do not use the old figure. |
| Table 4 | Adjacent-pair image experiment, including slope, 90% CI, and order effect | `train_savings.py` / current report. |
| Figure 3 | Image-share saving relationship on Slow 3G with timeout limitation stated in caption | Regenerate; no unsupported fast-network trend line. |

## Claims that must not appear without new evidence

- “ALO improves web performance” as a general causal claim.
- Any saving for lazy loading, script deferral, font preconnect, or media deferral other than the bounded image-removal evidence.
- A direct comparison with state-of-the-art systems unless a reproducible baseline experiment is added.
- Real-world generalisation beyond one collection machine, simulated network profiles, and the selected successful loads.
- Results from the old 71-site figures combined with the current 967-run results.
- A claim that the extension comparison is an A/B experiment; it is a single-run directional comparison.

## Pre-submission actions

1. Choose **one** journal and obtain the current official Word/LaTeX template from that publisher.
2. Supply the author order, affiliations, corresponding author, funding, conflict statement, data/code availability decision, and whether the implementation repository will be public at review time.
3. Re-run `train_new.py`, `train_model.py`, and `train_savings.py`; archive the command output, random seeds, package versions, and cross-fitted predictions used in every table/figure.
4. Add a literature review with verified primary sources. For IJ-AI, expand it to at least 25–30 relevant, mostly journal references. Do not pad references or cite works not read.
5. Independently edit the manuscript for author ownership, factual accuracy, English, and the selected publisher’s AI-use disclosure policy. Remove identifiers for IJWET double-blind review.
6. Submit to one venue only after all authors approve the final version.

## Official current sources consulted

- International Journal of Networked and Distributed Computing, [submission guidelines](https://link.springer.com/journal/44227/submission-guidelines) and [journal home](https://link.springer.com/journal/44227).
- IAES International Journal of Artificial Intelligence, [author guidelines and submission checklist](https://www.iaesjournal.org/index.php/ijai/about/submissions).
- International Journal of Web Engineering and Technology, [journal scope](https://www.inderscience.com/jhome.php?jcode=ijwet), [author guidance](https://www.inderscience.com/mobile/inauthors/index.php?pid=70), and [article-preparation rules](https://www.inderscience.com/mobile/inauthors/index.php?pid=71).
- IEEE Author Center, [article templates](https://journals.ieeeauthorcenter.ieee.org/create-your-ieee-journal-article/authoring-tools-and-templates/tools-for-ieee-authors/ieee-article-templates/) and [article structure](https://journals.ieeeauthorcenter.ieee.org/create-your-ieee-journal-article/create-the-text-of-your-article/structure-your-article/).
