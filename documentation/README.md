# Strategic Research Corpus (Not Product Documentation)

This `documentation/` directory is an **external strategic research corpus** compiled from 66 third-party reports, transcripts, and posts (`DOC-001`–`DOC-066`).

- **Unrelated to `docs/` product documentation.** It makes **0 product claims** and grants **0 write, qualification, or runtime authority**.
- **Not shipped in packages or containers.** Excluded via [MANIFEST.in](../MANIFEST.in) (`prune documentation`) and [.dockerignore](../.dockerignore) (`documentation/`).
- **For canonical DataForge documentation**, start with [README.md](../README.md), [docs/docs/index.md](../docs/docs/index.md), and the qualification matrix at [docs/operator/support.json](../docs/operator/support.json).

## Contents

| Path | Role |
| :--- | :--- |
| [00_CHARTER_AND_METHODOLOGY.md](./00_CHARTER_AND_METHODOLOGY.md) | Epistemic tags, two-epoch protocol, and six-bucket classification schema |
| [00_MASTER_INDEX.md](./00_MASTER_INDEX.md) | Complete `DOC-001`–`DOC-066` mapping across sources, dossiers, and synthesis |
| [00_corpus_manifest.json](./00_corpus_manifest.json) | Frozen machine manifest (SHA-256 digests, line/word counts, epoch status) |
| [01_sources/](./01_sources/) | 66 verbatim LF-normalized third-party sources plus `_manifest.csv` (**SHA-256 frozen — do not edit in place**) |
| [02_dossiers/](./02_dossiers/) | 14 channel dossiers covering `DOC-001`–`DOC-066` |
| [03_synthesis/](./03_synthesis/) | 5 cross-corpus synthesis ledgers (errata, matrix, blindspots, playbook, hypotheses) |
| [_tools/verify_corpus_integrity.py](./_tools/verify_corpus_integrity.py) | Stdlib-only integrity verifier |

## Verifying Integrity

Run the lightweight stdlib validator from the repository root (read-only unless `--unlock` is passed):

```powershell
python documentation/_tools/verify_corpus_integrity.py
```

It checks 66/66 population parity and LF SHA-256 digests against `00_corpus_manifest.json` and `01_sources/_manifest.csv`, 66/66 `## DOC-XXX` dossier sections, 5/5 synthesis ledgers, evidence anchors in `ERRATA_AND_VERIFICATION_LEDGER.md`, relative Markdown links (outside `01_sources/`), and secret patterns across the tree.

## Hygiene Status & Checksum-Frozen Residuals

In `00_*.md`, `02_dossiers/*.md`, and `03_synthesis/*.md`, absolute local `file:///` links were converted to repo-relative Markdown links (references to the nonexistent `dataforge/agent/prompts/` path were converted to inline code plain text), standalone Windows drive paths were replaced with generic repository / `<local-archive>` labels, and third-party email addresses were redacted to `[redacted-email]` (one synthetic placeholder address remains in [02_dossiers/09_sequoia_guide_dossier.md](./02_dossiers/09_sequoia_guide_dossier.md)).

The following items remain **untouched and await an owner archival decision** because changing them would alter checksum-frozen archive files or manifest provenance:

- `01_sources/` contains **5** third-party email addresses across **2** archived source files (`01_sources/Posts Context/ai-business-industry-and-perspectives.md` and `01_sources/South Park Commons/the-future-of-forward-deployed-engineering.md`). Editing them breaks SHA-256 verification.
- `01_sources/_manifest.csv` contains **66** rows recording original local Windows ingest paths.
- `00_corpus_manifest.json` (line 4) records the original local `corpus_origin` Windows folder path.
- `_tools/verify_corpus_integrity.py` contains harmless legacy comments/docstring references to the old local repo path; `00_CHARTER_AND_METHODOLOGY.md`, `02_dossiers/14_yc_guide_dossier.md`, and `03_synthesis/SOLO_FOUNDER_50_DOLLAR_PLAYBOOK.md` retain solo-founder methodology context (handle and `$50` credit constraint) pending retention review.
