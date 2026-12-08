# Architecture

    Primary sources -> review checklist -> dated Git-tracked catalog.json
                                             |                  |
                                  validate / snapshot diff     Python bindings
                                             |                  |
                                      CSV + JSON export     read-only local REST
                                             |
                                  daily/weekly research reports
    Public GitHub REST -> bounded impact collector -> monthly Markdown or JSON

| File | Responsibility |
| --- | --- |
| open_ai_intelligence_hub/data/ | Canonical reviewed JSON and generated CSV |
| open_ai_intelligence_hub/catalog.py | Source validation, decimal calculator, export and diff |
| open_ai_intelligence_hub/server.py | Read-only local HTTP API |
| open_ai_intelligence_hub/cli.py | Installed CLI, arguments, output handling |
| open_ai_intelligence_hub/report.py | Offline daily/weekly Markdown |
| open_ai_intelligence_hub/impact.py | Live public GitHub collector and report |
| docs/ | Design, research and review procedure |
| reports/ | Initial reproducible report examples |
| tests/ | Validation, boundary, API, CLI and impact fixtures |
| .github/workflows/ | Cross-platform CI and scheduled report generation |

A dated schema-versioned snapshot gives each row a stable ID and at least one resolvable upstream source reference. Sources have an observation date separate from report-generation time. Rates specify model, tier, inclusive input-token band, currency and unit. Rate edits and additions/removals appear in diffs; a verification-date-only change is not treated as a new rate.

The calculator uses one valid token band per entire request; cache reads are part of input. Tokenizers differ, and output can include billed reasoning. The estimator excludes cache writes/storage, tool fees, taxes, contracts, and unlisted tiers. Requests for prices not in the data fail honestly rather than defaulting to another provider or rate.

The local HTTP API binds to loopback and uses no credentials. No production hosting, remote provider proxy, automatic price updates, benchmark execution or storage of workload prompts is provided.
