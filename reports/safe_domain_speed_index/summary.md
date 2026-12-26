# 25-domain extension Speed Index experiment

Generated: 2026-12-12 17:52 IST

Lighthouse Speed Index, in milliseconds; lower is faster. One Lighthouse run per URL and condition.

| Condition | Valid runs | Median SI | Mean SI |
|---|---:|---:|---:|
| Control (no extension) | 25 | 1,918 ms | 2,268 ms |
| Advisor (automatic LLM) | 25 | 2,566 ms | 2,781 ms |
| Legacy extension (defaults) | 25 | 1,933 ms | 2,431 ms |

## Paired comparisons vs no extension

| Condition | Paired pages | Median saved | Mean saved | Faster | Same | Slower |
|---|---:|---:|---:|---:|---:|---:|
| Advisor (automatic LLM) | 25 | -255 ms | -513 ms | 8 | 0 | 17 |
| Legacy extension (defaults) | 25 | -15 ms | -163 ms | 12 | 0 | 13 |

## Interpretation notes

- One observation per page and condition; directional only, no statistical significance claim.
- Lighthouse desktop preset, provided network mode, fresh profile per visit, shuffled condition order per domain.
- The advisor ran in automatic mode and saved strategy decisions are recorded in results.csv.
- The older extension was tested with default toggles (link prefetch off). Its localhost:8000 service was unavailable.
- Raw Lighthouse JSON reports are in lighthouse_json/.
