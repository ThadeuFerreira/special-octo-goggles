# Data Lineage and Restore Contract

The code repository contains tooling and contracts only. All derived corpus data lives outside the checkout at the configurable `CORPUS_DATA_ROOT` (default: `D:\\Data\\book-corpus-pipeline`).

```text
inventory/corpus_inventory.db
stage2/{books,pilot,manifests}
releases/<release-id>/
training/{staging,approved,splits,manifests}
cache/
```

`training/approved` is intentionally empty until a reviewed extraction release is approved. Each release records source hashes, configuration/tool versions, artifact hashes, and the Git tag that produced the code. The source PDF/EPUB library remains separate and read-only.
