Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$templatePath = (Resolve-Path 'templates\ieee\conference-template-letter-2024.docx').Path
$outputDirectory = Join-Path (Get-Location) 'reports\ieee'
$outputDocx = Join-Path $outputDirectory 'ALO_IEEE_Conference_Draft.docx'
$outputPdf = Join-Path $outputDirectory 'ALO_IEEE_Conference_Draft.pdf'
New-Item -ItemType Directory -Force $outputDirectory | Out-Null

function Add-IEEEParagraph {
    param(
        [Parameter(Mandatory = $true)] $Document,
        [Parameter(Mandatory = $true)] [string] $Text,
        [Parameter(Mandatory = $true)] [string] $Style
    )
    $end = $Document.Content.End - 1
    $range = $Document.Range($end, $end)
    $range.Style = $Document.Styles.Item($Style)
    $range.Text = $Text + "`r"
}

function Add-IEEESection {
    param(
        [Parameter(Mandatory = $true)] $Document,
        [Parameter(Mandatory = $true)] [string] $Heading,
        [Parameter(Mandatory = $true)] [string[]] $Paragraphs
    )
    Add-IEEEParagraph -Document $Document -Text $Heading -Style 'Heading 1'
    foreach ($paragraph in $Paragraphs) {
        Add-IEEEParagraph -Document $Document -Text $paragraph -Style 'Normal'
    }
}

$word = New-Object -ComObject Word.Application
$word.Visible = $false
$word.DisplayAlerts = 0

try {
    $document = $word.Documents.Open($templatePath, $false, $false)
    $document.Content.Delete()
    foreach ($section in $document.Sections) {
        foreach ($headerFooter in @($section.Headers.Item(1), $section.Footers.Item(1))) {
            $headerFooter.Range.Text = ''
        }
    }

    Add-IEEEParagraph -Document $document -Text 'Adaptive Latency Prediction and Browser-Side Optimisation for Web Applications' -Style 'paper title'
    Add-IEEEParagraph -Document $document -Text 'Author name(s) to be inserted after the target IEEE venue confirms its review policy' -Style 'Author'
    Add-IEEEParagraph -Document $document -Text 'Affiliation, city, country, and corresponding-author email to be inserted before submission' -Style 'Affiliation'
    Add-IEEEParagraph -Document $document -Text 'Abstract--Web applications experience substantial load-time variation across page weights and network conditions, whereas client-side optimisation decisions are often made without a pre-load estimate of likely benefit. This paper presents Adaptive Latency Optimization (ALO), a browser-oriented system that predicts page-load time from total, script, and image bytes, request count, and network profile, then exposes a calibrated prediction range and qualified resource-specific recommendations. A controlled Chromium collection produced 967 successful cold-cache baseline runs from 279 websites under three simulated network profiles. Evaluation used five-fold cross-validation repeated three times with groups defined by website, preventing observations from the same website from occurring in both training and test folds. The deployed Extra Trees predictor achieved a mean R2 of 0.748 on log-transformed load time, with 4.5 s mean and 1.6 s median absolute error. A paired, order-aware image-removal study found a measurable association between image share and load-time reduction on the simulated Slow 3G profile, but no statistically distinguishable effect on the faster profiles. The results support network-aware, uncertainty-qualified guidance rather than universal optimisation claims.' -Style 'Abstract'
    Add-IEEEParagraph -Document $document -Text 'Index Terms--browser performance, latency prediction, machine learning, web engineering, web optimisation.' -Style 'Keywords'

    Add-IEEESection -Document $document -Heading 'I. INTRODUCTION' -Paragraphs @(
        'Web performance depends jointly on application design, resource composition, protocol behaviour, server response, and the network path experienced by a user. Resource Timing provides browser-visible transfer and timing information that can support measurement-based engineering [1]. However, a useful browser-side intervention requires a prediction before the outcome to be optimised is known. Features captured only during the navigation, such as time to first byte, are unsuitable for this pre-load decision because they leak information from the target outcome.',
        'ALO is a prototype that collects controlled browsing observations, estimates load time before navigation from page-weight and network descriptors, and surfaces recommendations through a FastAPI dashboard and a Chrome extension. The work addresses two practical questions: whether a compact pre-load feature set can predict latency on unseen websites, and whether page-image removal has a repeatable, network-dependent association with load-time change. The paper does not claim that every browser optimisation improves every site. In particular, client-side extensions can be constrained by the preload scanner, cross-origin timing restrictions, and caching effects.',
        'The contribution is fourfold. First, ALO uses a compact predictor comprising total bytes, script bytes, image bytes, request count, and a network-profile indicator. Second, the evaluation uses website-grouped repeated cross-validation so that a website cannot appear in both training and held-out folds. Third, the deployed API returns a range calibrated from held-out errors rather than relying only on ensemble spread. Fourth, an adjacent-pair experiment models execution order while studying image removal, separating apparent savings from cache and content-delivery effects.'
    )

    Add-IEEESection -Document $document -Heading 'II. SYSTEM DESIGN' -Paragraphs @(
        'ALO contains a collector, a predictor service, a browser extension, and a dashboard. The collector uses Chromium automation with controlled cache, CPU, and network settings to record page-load duration and page-resource composition. The predictor service accepts a network profile and page-weight description. For pages visited through the extension, resource entries provide disclosed transfer sizes; where cross-origin resources do not disclose size, the system uses a type-specific median estimate. The extension sends measured page statistics to the service after a page load and can apply best-effort image lazy loading, selected script deferral, media preload changes, and a font preconnect.',
        'The predictor intentionally excludes post-load features. The final deployed Extra Trees model uses 300 trees and minimum leaf size two. Its inputs are total network bytes, script bytes, image bytes, request count, and one-hot network profile. The target is z = log(1 + y), where y is page-load time in milliseconds. The final estimate is obtained by inverse transformation: y_hat = exp(f(x)) - 1. Extra Trees was chosen because randomized tree ensembles can capture nonlinear interactions without requiring a parametric latency model [2]. A readable single decision tree remains available for the dashboard rule view but is not the deployed predictor.',
        'The service communicates uncertainty as a held-out-error interval. Residual quantiles are estimated by profile and predicted-speed bucket. This choice was made after the tree-vote spread showed undercoverage: its nominal 80% interval covered 67% of held-out pages. The cross-fitted residual intervals obtained 77.8% overall coverage, close to but below the intended 80%; the interface therefore labels the output as a likely range rather than a confidence guarantee.'
    )

    Add-IEEESection -Document $document -Heading 'III. EXPERIMENTAL METHOD' -Paragraphs @(
        'The current dataset contains 967 usable baseline observations from 279 websites. Inclusion required the baseline variant, cold cache, 1x CPU setting, successful navigation, more than one request, and a page-load time above 100 ms. Chromium DevTools network profiles were No_Throttle, Fast_4G (40 ms round-trip time and 9 Mbit/s), and Slow_3G (400 ms round-trip time and 400 kbit/s). Failed navigations were retained in a separate log and excluded from supervised regression; this produces survivorship bias, especially for pages that time out on Slow_3G.',
        'Evaluation uses five folds repeated three times. Grouping by website is essential because repeated observations of a website have similar resource composition; a random row split would place related observations in training and test data and inflate the apparent generalisation performance. The primary metric is R2 on the log-transformed target. Mean and median absolute errors are also reported after inverse transformation because time errors are directly interpretable by browser users. The median-load baseline provides a non-learning reference.',
        'The optimisation experiment compares baseline with a no_images variant. Earlier breadth-first observations had a median 71-hour separation between a URL baseline and image-removal run, and they exhibited large drift. The reported analysis instead focuses on 253 adjacent pairs collected within one hour, with condition order alternated. For each profile, saving is modelled against image-byte share and whether the no_images condition executed second. Removing images is an upper bound on practical image optimisation: it is not equivalent to responsive loading, compression, or an extension that alters attributes after parsing.'
    )

    Add-IEEEParagraph -Document $document -Text 'TABLE I. WEBSITE-GROUPED CROSS-VALIDATION ON THE 967-RUN DATASET' -Style 'table head'
    $insertAt = $document.Content.End - 1
    $tableRange = $document.Range($insertAt, $insertAt)
    $table = $document.Tables.Add($tableRange, 4, 3)
    $table.Style = 'Table Grid'
    $table.Cell(1, 1).Range.Text = 'Model'
    $table.Cell(1, 2).Range.Text = 'R2 (log target)'
    $table.Cell(1, 3).Range.Text = 'Absolute error'
    $table.Cell(2, 1).Range.Text = 'Median estimate'
    $table.Cell(2, 2).Range.Text = 'n/a'
    $table.Cell(2, 3).Range.Text = '12.1 s mean'
    $table.Cell(3, 1).Range.Text = 'Decision tree'
    $table.Cell(3, 2).Range.Text = '0.698 +/- 0.027'
    $table.Cell(3, 3).Range.Text = '5.0 s mean; 1.9 s median'
    $table.Cell(4, 1).Range.Text = 'Extra Trees (deployed)'
    $table.Cell(4, 2).Range.Text = '0.748 +/- 0.026'
    $table.Cell(4, 3).Range.Text = '4.5 s mean; 1.6 s median'
    for ($row = 1; $row -le 4; $row++) {
        for ($column = 1; $column -le 3; $column++) {
            $cellRange = $table.Cell($row, $column).Range
            $cellRange.End = $cellRange.End - 1
            $cellRange.Style = if ($row -eq 1) { 'table col head' } else { 'table copy' }
        }
    }
    Add-IEEESection -Document $document -Heading 'IV. RESULTS AND DISCUSSION' -Paragraphs @(
        'Table I summarizes held-out-site performance. The compact Extra Trees predictor achieved R2 = 0.748 +/- 0.026 and reduced mean absolute error to 4.5 s from the 12.1 s median-estimate baseline. It outperformed the readable decision tree in all 15 paired held-out folds, with mean delta R2 = 0.050 and Wilcoxon p = 0.0001. The four-feature page representation was retained because adding seven composition features changed unseen-site performance by only delta R2 = 0.003 (p = 0.93), while removing script or image bytes reduced performance.',
        'Network profile is the dominant input. Held-out permutation importance measured a 0.98 reduction in R2 when profile was shuffled, compared with 0.23 for total bytes, 0.14 for script bytes, 0.11 for request count, and 0.05 for image bytes. Performance was highest under Slow_3G (R2 = 0.92; mean error 3.3 s), followed by Fast_4G (R2 = 0.64; mean error 6.1 s) and No_Throttle (R2 = 0.53; mean error 3.6 s). The Fast_4G profile remains the principal error case. Its heavy-tail errors are not explained by the retained inputs and may reflect server, CDN, or protocol effects not available before navigation.',
        'The image-removal experiment supports a conditional conclusion. On 62 adjacent Slow_3G pairs, the fitted image-share slope was 0.94 with a 90% confidence interval of 0.88 to 0.97. The estimated order effect was zero. On Fast_4G, the slope was 0.02 (90% interval -0.14 to 0.56) with a 0.14 order effect; on No_Throttle, the slope was 0.06 (-0.15 to 0.66) with a 0.19 order effect. Thus, the evidence supports image-related savings on the bandwidth-constrained profile only. It does not support a general claim that image intervention produces measurable savings on fast links.',
        'A separate one-run-per-condition extension comparison included 25 sites. Fifteen sites were faster with ALO; the median load-time difference was 148 ms and the mean was 307 ms. This comparison is descriptive rather than causal: it lacks replicated runs, controlled server state, and a user-centred rendering metric. It is included to establish that the extension can be evaluated on real pages, not as proof of broad performance improvement.'
    )

    Add-IEEESection -Document $document -Heading 'V. THREATS TO VALIDITY' -Paragraphs @(
        'The study is bounded by its collection design. Measurements came from one machine with simulated DevTools profiles, and the profiles cannot represent the full variation in radio access, congestion, routing, device contention, or server geography experienced in deployment. Slow_3G timeouts disproportionately remove heavy baseline pages: 40% of baseline runs but 26% of no_images runs timed out. Consequently, the Slow_3G image estimate describes pages that completed within the timeout.',
        'The model estimates page-load time rather than a complete user experience. Load, First Contentful Paint, Largest Contentful Paint, and responsiveness may differ, particularly when an optimisation postpones work. In addition, Resource Timing may hide transfer sizes for cross-origin resources without Timing-Allow-Origin. The extension estimates compensate with type-specific medians, but this can be inaccurate for a page whose hidden resources differ from the training distribution. Finally, the work compares model families on a fixed dataset; it is not a benchmark against every web-performance system.'
    )

    Add-IEEESection -Document $document -Heading 'VI. CONCLUSION' -Paragraphs @(
        'ALO demonstrates that a compact, pre-load feature set can provide useful, website-held-out latency estimates under controlled network profiles. The deployed Extra Trees predictor obtained R2 = 0.748 +/- 0.026 with 4.5 s mean absolute error across 967 successful cold-cache runs from 279 websites. Its uncertainty range is calibrated on held-out errors, and its browser recommendations are intentionally qualified. The paired image experiment found support for an image-byte effect only under the simulated Slow_3G profile; fast-network evidence is inconclusive. Future work should add replicated, paired measurements for scripts, fonts, and media; evaluate rendering and responsiveness metrics; include real-device and real-network diversity; and compare the extension against explicit no-intervention baselines under controlled cache and server conditions.'
    )

    Add-IEEEParagraph -Document $document -Text 'ACKNOWLEDGMENT' -Style 'Heading 1'
    Add-IEEEParagraph -Document $document -Text 'To be completed by the authors. Remove this section if no acknowledgement is required.' -Style 'Normal'
    Add-IEEEParagraph -Document $document -Text 'REFERENCES' -Style 'Heading 1'
    $references = @(
        '[1] W3C, "Resource Timing Level 2," W3C Recommendation, 2022. [Online]. Available: https://www.w3.org/TR/resource-timing-2/',
        '[2] P. Geurts, D. Ernst, and L. Wehenkel, "Extremely randomized trees," Machine Learning, vol. 63, no. 1, pp. 3-42, 2006, doi: 10.1007/s10994-006-6226-1.',
        '[3] L. Breiman, "Random forests," Machine Learning, vol. 45, no. 1, pp. 5-32, 2001, doi: 10.1023/A:1010933404324.',
        '[4] J. R. Quinlan, C4.5: Programs for Machine Learning. San Mateo, CA, USA: Morgan Kaufmann, 1993.',
        '[5] Chromium Authors, "Chrome DevTools Protocol: Network emulation," 2026. [Online]. Available: https://chromedevtools.github.io/devtools-protocol/tot/Network/',
        '[6] W3C, "Navigation Timing Level 2," W3C Recommendation, 2020. [Online]. Available: https://www.w3.org/TR/navigation-timing-2/',
        '[7] P. J. Rousseeuw and C. Croux, "Alternatives to the median absolute deviation," Journal of the American Statistical Association, vol. 88, no. 424, pp. 1273-1283, 1993, doi: 10.1080/01621459.1993.10476408.',
        '[8] J. Demsar, "Statistical comparisons of classifiers over multiple data sets," Journal of Machine Learning Research, vol. 7, pp. 1-30, 2006.',
        '[9] T. Fawcett, "An introduction to ROC analysis," Pattern Recognition Letters, vol. 27, no. 8, pp. 861-874, 2006, doi: 10.1016/j.patrec.2005.10.010.'
    )
    foreach ($reference in $references) {
        Add-IEEEParagraph -Document $document -Text $reference -Style 'references'
    }

    $document.SaveAs2($outputDocx, 16)
    $document.ExportAsFixedFormat($outputPdf, 17)
    $document.Close($false)
}
finally {
    $word.Quit()
    [void][Runtime.InteropServices.Marshal]::ReleaseComObject($word)
}

Write-Output $outputDocx
Write-Output $outputPdf
