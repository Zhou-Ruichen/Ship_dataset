# ncei/code — legacy download scripts (frozen)

This directory holds only the legacy round-2 download scripts, kept in place
until the remaining legacy download ends:

- `41_tier_a_gapfill.py` — the legacy platforms_tree downloader
  (inventory → diff → fetch → merge), still used by the old download path.
- `download_tier_a_round2.py` — the first tier-A downloader, superseded
  by 41.
- `41_gzip_preflight.py` — fail-closed `gzip -t` verification.
- `32_mb_round2_completeness.py` — historical completeness audit.

Their replacement is the unified downloader
`python -m ncei.download <command>` ([`ncei/download/README.md`](../download/README.md));
after the old download ends, the download owner archives these four scripts
and records them in `docs/code_archive.md`.

## Where the processing code went

- Trackline/MGD77T chain: `python -m ncei.trackline <command>`; the 19 current
  commands are listed in `ncei/trackline/README.md`.
- Streaming round-2 swath chain:
  `python -m ncei.swath {census,run,points,coverage}`; see
  `ncei/swath/README.md`.
- Frozen analyses (Step 08 validation pack 14–22, network bias 27,
  interpolation holdout 29) and the completed seamount-candidate delivery:
  archived; recover the source at commit `1900142`. Reports and products
  remain under `ncei/docs/` and `ncei/derived/`.
- Download-value ranking (stage 38): `python -m ncei.download rank`.

Old `ncei/code/NN_*.py` paths in historical reports and manifests resolve
through the table in `docs/code_archive.md`.
