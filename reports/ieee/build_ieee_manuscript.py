"""Build an IEEE draft by retaining the supplied template's named styles."""
from copy import deepcopy
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from docx import Document

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = ROOT / "templates" / "ieee" / "conference-template-letter-2024.docx"
OUTPUT = Path(__file__).resolve().parent / "ALO_IEEE_Conference_Draft.docx"


def make_transitional_copy(source: Path, destination: Path) -> None:
    """python-docx requires transitional OOXML; preserve all template parts."""
    with ZipFile(source) as archive, ZipFile(destination, "w", ZIP_DEFLATED) as repaired:
        for item in archive.infolist():
            data = archive.read(item.filename)
            if item.filename.endswith((".xml", ".rels")):
                data = data.replace(
                    b"http://purl.oclc.org/ooxml/officeDocument/relationships/officeDocument",
                    b"http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument",
                )
                data = data.replace(
                    b"http://purl.oclc.org/ooxml/officeDocument/relationships/",
                    b"http://schemas.openxmlformats.org/officeDocument/2006/relationships/",
                )
                data = data.replace(
                    b"http://purl.oclc.org/ooxml/wordprocessingml/main",
                    b"http://schemas.openxmlformats.org/wordprocessingml/2006/main",
                )
                data = data.replace(
                    b"http://purl.oclc.org/ooxml/",
                    b"http://schemas.openxmlformats.org/",
                )
            repaired.writestr(item, data)


def add_paragraph(document: Document, text: str, style: str) -> None:
    document.add_paragraph(text, style=style)


def add_section(document: Document, heading: str, paragraphs: list[str]) -> None:
    add_paragraph(document, heading, "Heading 1")
    for paragraph in paragraphs:
        add_paragraph(document, paragraph, "Normal")


OUTPUT.parent.mkdir(parents=True, exist_ok=True)
make_transitional_copy(TEMPLATE, OUTPUT)
document = Document(OUTPUT)
section_properties = deepcopy(document._element.body.sectPr)
for child in list(document._element.body):
    document._element.body.remove(child)
document._element.body.append(section_properties)

add_paragraph(
    document,
    "Adaptive Latency Prediction and Browser-Side Optimisation for Web Applications",
    "paper title",
)
add_paragraph(
    document,
    "Author name(s) to be inserted after the target IEEE venue confirms its review policy",
    "Author",
)
add_paragraph(
    document,
    "Affiliation, city, country, and corresponding-author email to be inserted before submission",
    "Affiliation",
)
add_paragraph(
    document,
    "Abstract--Web applications experience substantial load-time variation across page weights and network conditions, whereas client-side optimisation decisions are often made without a pre-load estimate of likely benefit. This paper presents Adaptive Latency Optimization (ALO), a browser-oriented system that predicts page-load time from total, script, and image bytes, request count, and network profile, then exposes a calibrated prediction range and qualified resource-specific recommendations. A controlled Chromium collection produced 967 successful cold-cache baseline runs from 279 websites under three simulated network profiles. Evaluation used five-fold cross-validation repeated three times with groups defined by website, preventing observations from the same website from occurring in both training and test folds. The deployed Extra Trees predictor achieved a mean R2 of 0.748 on log-transformed load time, with 4.5 s mean and 1.6 s median absolute error. A paired, order-aware image-removal study found a measurable association between image share and load-time reduction on the simulated Slow 3G profile, but no statistically distinguishable effect on the faster profiles. The results support network-aware, uncertainty-qualified guidance rather than universal optimisation claims.",
    "Abstract",
)
add_paragraph(
    document,
    "Index Terms--browser performance, latency prediction, machine learning, web engineering, web optimisation.",
    "Keywords",
)

add_section(document, "I. INTRODUCTION", [
    "Web performance depends jointly on application design, resource composition, protocol behaviour, server response, and the network path experienced by a user. Resource Timing provides browser-visible transfer and timing information that can support measurement-based engineering [1]. A browser-side intervention, however, needs an estimate before the load to be improved is known. Features captured during navigation, such as time to first byte, are unsuitable for this pre-load decision because they leak information from the target outcome.",
    "Adaptive Latency Optimization (ALO) is a prototype that collects controlled browsing observations, estimates load time from page-weight and network descriptors, and exposes recommendations through a FastAPI dashboard and Chrome extension. This paper asks whether a compact, pre-load feature set predicts latency on unseen websites and whether image removal has a repeatable network-dependent association with load-time change. It does not claim that every browser optimisation improves every site.",
    "The contributions are a compact page-weight predictor, website-grouped repeated cross-validation, a held-out-error uncertainty interval, and an order-aware paired experiment for image removal. These choices distinguish predictive usefulness from causal claims about the extension."
])
add_section(document, "II. SYSTEM DESIGN", [
    "ALO contains a Chromium-based collector, a predictor service, a browser extension, and a dashboard. The collector records page-load duration and resource composition under controlled cache, CPU, and network settings. The predictor receives total network bytes, script bytes, image bytes, request count, and a simulated network profile. Resource Timing entries provide disclosed transfer sizes; where cross-origin resources do not disclose size, the extension uses a type-specific median estimate.",
    "The deployed model is an Extra Trees regressor with 300 trees and minimum leaf size two. The target is z = log(1 + y), where y is page-load time in milliseconds; the output is transformed back as y_hat = exp(f(x)) - 1. Randomized tree ensembles capture nonlinear interactions without assuming a parametric latency relation [2]. A readable single decision tree is retained for the dashboard, but Extra Trees is used for prediction.",
    "Prediction ranges are calibrated from held-out residual quantiles by network profile and predicted-speed bucket. Ensemble-tree spread was overconfident: its nominal 80% interval covered 67% of held-out pages. The residual approach achieved 77.8% cross-fitted coverage overall and is presented as a likely range, not a coverage guarantee."
])
add_section(document, "III. EXPERIMENTAL METHOD", [
    "The dataset contains 967 usable cold-cache baseline observations from 279 websites. Inclusion required a successful baseline navigation, 1x CPU, more than one request, and load time above 100 ms. Network profiles were No_Throttle, Fast_4G (40 ms round-trip time and 9 Mbit/s), and Slow_3G (400 ms and 400 kbit/s). Failed navigations were logged but excluded from regression, creating survivorship bias for slow pages.",
    "Evaluation uses five folds repeated three times, grouping all observations from a website into one fold. This prevents related runs from a site appearing in both training and test data. The primary measure is R2 on the log target, alongside mean and median absolute error after inverse transformation. The median estimate is the non-learning baseline.",
    "The image experiment compares the baseline with a no_images variant. Earlier breadth-first measurements had a median 71-hour separation and showed drift. The reported analysis focuses on 253 adjacent pairs collected within one hour, alternating condition order. Saving is modelled against image-byte share and an indicator for whether image removal ran second. Complete image removal is an upper bound, not an estimate of every practical image optimisation."
])

add_paragraph(document, "TABLE I. WEBSITE-GROUPED CROSS-VALIDATION ON THE 967-RUN DATASET", "table head")
table = document.add_table(rows=4, cols=3)
values = [
    ("Model", "R2 (log target)", "Absolute error"),
    ("Median estimate", "n/a", "12.1 s mean"),
    ("Decision tree", "0.698 +/- 0.027", "5.0 s mean; 1.9 s median"),
    ("Extra Trees (deployed)", "0.748 +/- 0.026", "4.5 s mean; 1.6 s median"),
]
for row, row_values in zip(table.rows, values):
    for cell, value in zip(row.cells, row_values):
        cell.text = value
        for paragraph in cell.paragraphs:
            paragraph.style = "table col head" if row == table.rows[0] else "table copy"

add_section(document, "IV. RESULTS AND DISCUSSION", [
    "Table I reports held-out-site performance. The compact Extra Trees predictor achieved R2 = 0.748 +/- 0.026 and reduced mean absolute error to 4.5 s from the 12.1 s median-estimate baseline. It outperformed the readable decision tree in all 15 paired held-out folds, with mean delta R2 = 0.050 and Wilcoxon p = 0.0001. The compact feature set was retained because seven additional composition features changed unseen-site performance by only delta R2 = 0.003 (p = 0.93).",
    "Network profile is the dominant input. Held-out permutation importance was 0.98 for profile, 0.23 for total bytes, 0.14 for script bytes, 0.11 for request count, and 0.05 for image bytes. Performance was highest on Slow_3G (R2 = 0.92; mean error 3.3 s), followed by Fast_4G (R2 = 0.64; 6.1 s) and No_Throttle (R2 = 0.53; 3.6 s). Fast_4G remains the principal error case, suggesting unobserved server, CDN, or protocol factors.",
    "The image experiment supports a conditional conclusion. On 62 adjacent Slow_3G pairs, the image-share slope was 0.94 with a 90% interval of 0.88 to 0.97. On Fast_4G, the slope was 0.02 (90% interval -0.14 to 0.56); on No_Throttle, it was 0.06 (-0.15 to 0.66). The fast-network effects are not distinguishable from zero, so the evidence supports image-related savings only on the simulated bandwidth-constrained profile.",
    "A separate one-run-per-condition extension comparison included 25 sites. Fifteen sites were faster, with a 148 ms median and 307 ms mean load-time difference. This is descriptive rather than causal because it lacks repeated runs, controlled server state, and rendering-metric analysis."
])
add_section(document, "V. THREATS TO VALIDITY", [
    "Measurements came from one machine with simulated profiles and cannot represent all radio, congestion, routing, device, or server variation. Slow_3G timeouts disproportionately remove heavy baseline pages: 40% of baseline runs but 26% of no_images runs timed out. The image estimate therefore describes pages that completed within the timeout.",
    "The model estimates load time, not a complete user experience. First Contentful Paint, Largest Contentful Paint, and responsiveness can change differently when work is deferred. Resource Timing can hide cross-origin transfer sizes, and type-specific median estimates can be wrong for a particular page. The study compares model families on one dataset; it is not a benchmark against every web-performance system."
])
add_section(document, "VI. CONCLUSION", [
    "ALO shows that a compact pre-load feature set can give useful held-out-site latency estimates under controlled network profiles. The Extra Trees predictor obtained R2 = 0.748 +/- 0.026 with 4.5 s mean absolute error across 967 successful cold-cache runs from 279 websites. Its uncertainty range is calibrated on held-out errors, and its recommendations are deliberately qualified. Future work should add replicated paired measurements for scripts, fonts, and media; include real-device and real-network diversity; and evaluate rendering and responsiveness alongside page-load time."
])
add_paragraph(document, "ACKNOWLEDGMENT", "Heading 1")
add_paragraph(document, "To be completed by the authors. Remove this section if no acknowledgement is required.", "Normal")
add_paragraph(document, "REFERENCES", "Heading 1")
for reference in [
    '[1] W3C, "Resource Timing Level 2," W3C Recommendation, 2022. [Online]. Available: https://www.w3.org/TR/resource-timing-2/',
    '[2] P. Geurts, D. Ernst, and L. Wehenkel, "Extremely randomized trees," Machine Learning, vol. 63, no. 1, pp. 3-42, 2006, doi: 10.1007/s10994-006-6226-1.',
    '[3] L. Breiman, "Random forests," Machine Learning, vol. 45, no. 1, pp. 5-32, 2001, doi: 10.1023/A:1010933404324.',
    '[4] J. R. Quinlan, C4.5: Programs for Machine Learning. San Mateo, CA, USA: Morgan Kaufmann, 1993.',
    '[5] Chromium Authors, "Chrome DevTools Protocol: Network emulation," 2026. [Online]. Available: https://chromedevtools.github.io/devtools-protocol/tot/Network/',
    '[6] W3C, "Navigation Timing Level 2," W3C Recommendation, 2020. [Online]. Available: https://www.w3.org/TR/navigation-timing-2/',
    '[7] J. Demsar, "Statistical comparisons of classifiers over multiple data sets," Journal of Machine Learning Research, vol. 7, pp. 1-30, 2006.',
]:
    add_paragraph(document, reference, "references")

document._element.body.remove(section_properties)
document._element.body.append(section_properties)
document.save(OUTPUT)
print(OUTPUT)
