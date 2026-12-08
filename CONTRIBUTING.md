# Contributing

For a data change include upstream evidence, observation date, model ID, pricing scope and unit. Do not include private prompts, credentials, nonpublic benchmarks, raw downloads, or copied vendor documentation.

Practical first contributions:

- Model a verified provider pricing scope the catalog currently refuses to estimate, with explicit boundary tests.
- Add a benchmark-run schema and verify one public run with suite, harness revision and cited metric.
- Add a source-change helper that emits a draft for review but cannot accept a rate automatically.
- Add a registry download collector that preserves the real measurement window and leaves missing statistics unmeasured.

Run oaih validate and python -B -m unittest discover -s tests -v. Regenerate CSV after changing the canonical snapshot. State limitations in your PR.
