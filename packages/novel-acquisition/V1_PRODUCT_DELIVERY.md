# Novel Acquisition v1 Product Delivery

## Outcome

This branch promotes the accepted v0.2.2 + v0.3 + v0.4 overlay into a real Python package at:

`packages/novel-acquisition/`

The product target is practical acquisition:

`book name -> real candidates -> selected source -> acquisition -> TXT/EPUB/HTML/Canonical outputs -> saved file paths`

## Changes

- Assembled the prior acceptance overlays into one installable package (`novel-acquisition`).
- Replaced the v0.4 subprocess Spirit adapter path with an in-process `SpiritEngineAdapter` wrapper around the installed `novel_downloader` engine.
- Switched product-mode Spirit normalization to lenient integrity handling (`strict=False`): usable chapters are delivered, skipped chapters are reported in metadata, and strict acceptance mode remains available.
- Changed missing requested human resource exports from hard failure to `completed_with_warnings` so Canonical/TXT outputs are still delivered.
- Added a fast biquge520 fallback downloader under `tools/quick_biquge520.py` for real-world mirror acquisition when the upstream engine path is slow.

## Verified locally

```bash
cd packages/novel-acquisition
python -m pip install -e .
python -m unittest discover -s tests -v
```

Result: `42/42 OK` on Windows Python 3.11.

## Real full-book delivery

The v1 fallback path was run against 《刀剑神皇》:

```bash
python tools/quick_biquge520.py \
  --output "D:\\Downloads\\刀剑神皇-v1-product.txt" \
  --raw-dir "./quick_raw/biquge520-6-6475" \
  --workers 12
```

Observed result:

- discovered chapters: 1384
- output: `D:\Downloads\刀剑神皇-v1-product.txt`
- size: 11,879,958 bytes
- content spot checks: opening chapter `0001、洗剑池边换新生`, ending marker `0140、大结局`, and final new-book notice are present
- approximate non-whitespace characters: 3,906,117

The in-process engine path was also smoke-tested with the same book and produced TXT/EPUB/HTML/Canonical outputs for a two-chapter run through `novel-acquire get`.

## Practical stance

The acceptance gate remains useful for proving integrity, but the product path now prioritizes delivering usable files. Strict completeness can still be used for formal validation; product mode should return assets plus warnings instead of refusing partial-but-useful acquisitions.
