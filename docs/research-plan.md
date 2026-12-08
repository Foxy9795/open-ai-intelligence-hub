# Research and maintenance

1. **Daily**: review approved first-party sources and release notes. Record source URL, observed date, model and pricing scope. A temporarily unavailable source is stale, not deleted.
2. **Weekly**: cross-check prices against the individual model documentation and compare approved snapshots. Report the prior baseline date, clear numeric deltas and deadlines. Use a model-provider source when facts conflict; omit rates when terms cannot be verified.
3. **Benchmark data**: require suite variant, harness revision, model revision, configuration, task count, units and upstream evidence before ingesting any model score. Keep vendor-reported scores separate from independent reproductions. The seed contains benchmark-suite metadata only.
4. **Tools**: prefer official repos, release notes and docs. Record interoperability and upstream license evidence before making feature or rights claims.
5. **Monthly**: read public GitHub metadata, merged PRs and release asset data. Report rates and counters only in the scope actually measured.

To update: preserve the old snapshot in Git; edit its dated successor and the relevant source records; validate and export the canonical successor; review its diff; regenerate CSV and reports; document the change. The scheduled workflow reads commits and emits artifacts. It neither contacts providers nor auto-approves newly researched claims.

## Impact reports

- Star/fork counts are the API's current counters, not how many were added that month.
- Release asset download counters are cumulative and may include checksums; they do not measure registry installations or unique people.
- Merges use timestamps in the requested calendar month. External contributor counts are distinct visible outside accounts; the GitHub association field and bot exclusion are only proxies, not identity proof.
- Unavailable endpoints, caps and errors are marked unmeasured. Registry downloads and dependent repos are not collected by this version.
- Use counts to improve real product adoption, not to assert eligibility or optimize vanity metrics.

## Collaboration

Useful work includes benchmark schema fixtures, a draft-only source-change adapter, better pricing-scope validation and a downstream CSV example. Confirm venue and project etiquette before any public outreach. Ask the owner to authorize channel and wording. Never trade engagement, create fake actors, manufacture contributions, or republish provider materials.
