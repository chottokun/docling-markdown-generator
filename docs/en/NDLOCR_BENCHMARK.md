# NDLOCR-Lite (`--ocr-engine ndlocr`) Japanese OCR Benchmark & Design Analysis

Language: [English](NDLOCR_BENCHMARK.md) | [日本語](../NDLOCR_BENCHMARK.md)

This document summarizes benchmark results, design decisions, and practical guidelines for integrating [api-ndlocr-lite](https://github.com/chottokun/api-ndlocr-lite) into `docling-markdown-generator` as an optional OCR plugin (`ocr_engine="ndlocr"`), evaluated across **6 synthetic scanned PDFs** and **30 real-world public Japanese images**.

---

## 1. Executive Summary (When to Use What)

| Document Type | Recommended Setup | Rationale (Benchmark Evidence) |
| :--- | :--- | :--- |
| **Horizontal business docs, 2-column papers, multi-table PDFs, handwritten Japanese** | **`docling-markdown-generator --ocr-engine ndlocr`** | Preserves table structure via Docling `TableFormer` while avoiding RapidOCR's Simplified Chinese glyph corruption (e.g., `資產`). Achieved 99.73% on 2-column, 100.00% on multi-table, **3.4x higher line exact-match on handwriting** (41.82% vs 12.30%), and ~30–36% faster CPU inference on dense pages. |
| **Receipts, street/product boards, wide-spaced vertical books** | **Call `api-ndlocr-lite` (`/v1/ocr`) directly** | Docling's `LayoutModel` can misclassify photo-like receipts/boards as `Picture` blocks, and its `ReadingOrderModel` reverses wide-spaced vertical columns (left-to-right). Direct API calls stay stable (95.21% on real receipts, 97.46% on wide vertical). |
| **Strict symbol/alphanumeric transcription (`㎡`, `¥`, `〒`)** | **`rapidocr` or `DOCLING_PIPELINE=vlm`** | NDLOCR-Lite tends to normalize full-width punctuation to half-width (`():`) and occasionally misreads modern unit symbols. |

---

## 2. Benchmark 1: Structured Synthetic Scanned PDFs (6 Fixtures)

Generated via Python (`Pillow` + `Noto Sans/Serif CJK JP`) without embedded text layers to isolate specific layout and degradation challenges:
- **① `01_horizontal_table`** (427 chars, 200 DPI): Horizontal report + 4×5 bordered table + old kanji (`國・學・櫻`) & unit symbols (`㎡・℃・〒`)
- **② `02_vertical_novel`** (154 chars, 200 DPI): Vertical text, 10 columns (`110px` pitch)
- **③ `03_lowres_tilted`** (208 chars, 120 DPI): Invoice-style text + **1.8° tilt + GaussianBlur (`r=0.5`) + 1,500 noise pixels**
- **④ `04_two_column_academic`** (378 chars, 200 DPI): 2-column Japanese technical paper
- **⑤ `05_old_kanji_vertical`** (118 chars, 200 DPI): Vertical document with historical kanji (`130px` wide pitch)
- **⑥ `06_dense_multi_table`** (255 chars, 200 DPI): Small 20px text across two 5×4 bordered tables

Each cell shows **NFKC Accuracy / Raw Accuracy (seconds per page, warmed-up CPU)**:

| Fixture | `docling-rapidocr` | `docling-ndlocr` | `docling-ndlocr-inc` | `api-ndlocr-direct` |
| :--- | :---: | :---: | :---: | :---: |
| **① Horizontal + Table** | 99.07% / 97.19% (9.92s) | **98.83% / 95.55% (6.38s)** | 97.90% / 94.61% (6.23s) | 16.78% / 12.88% ※1 (4.24s) |
| **② Vertical (Standard)** | 9.74% / 9.74% (3.12s) | **97.40% / 97.40% (3.81s)** | **97.40% / 97.40% (3.62s)** | **97.40% / 97.40% (2.34s)** |
| **③ Low-res + Tilted** | **99.02% / 94.12% (2.78s)** | 98.53% / 90.69% (4.20s) | 98.04% / 90.20% (3.84s) | 96.08% / 88.24% (2.62s) |
| **④ 2-Column Paper** | 98.67% / 96.82% (7.03s) | **99.73% / 97.61% (4.47s)** | **99.73% / 97.61% (4.38s)** | 99.47% / 97.35% (2.90s) |
| **⑤ Vertical Old Kanji (Wide)** | 11.02% / 11.02% (2.81s) | 11.02% / 11.02% ※2 (3.69s) | 11.02% / 11.02% ※2 (3.52s) | **97.46% / 97.46% (2.12s)** |
| **⑥ Dense Multi-Table** | 99.61% / 99.61% (11.45s) | **100.00% / 100.00% (7.82s)** | **100.00% / 100.00% (7.88s)** | -156.08% / -156.08% ※1 (4.84s) |

- ※1 `api-ndlocr-direct`'s `TableCenterNet` duplicated table cells on bordered grids; pairing NDLOCR with Docling's `TableFormer` (`docling-ndlocr`) resolved this completely.
- ※2 In ⑤, NDLOCR recognized characters at 97.46% accuracy, but Docling's `ReadingOrderModel` ordered wide-spaced vertical columns left-to-right.

---

## 3. Benchmark 2: Public Real-World Japanese Datasets (30 Images)

Evaluated on 10 images per domain from [llm-jp/jawildtext](https://huggingface.co/datasets/llm-jp/jawildtext) (`handwriting_ocr`, `board_vqa`) and [IngCrowd/japanese-receipts-detailed](https://huggingface.co/datasets/IngCrowd/japanese-receipts-detailed) (`receipts_real`, CC BY-NC 4.0), after applying the 8MB auto-compression fix (0 errors across all 30 images):

| Domain (10 images each) | Engine | Char Recall (NFKC) | Char F1 | Line Exact Match (Token Recall) |
| :--- | :--- | :---: | :---: | :---: |
| **Handwriting** (`handwriting_ocr`) | `docling-rapidocr`<br>**`docling-ndlocr`**<br>`api-ndlocr-direct` | 83.84%<br>**85.06%**<br>84.54% | 84.41%<br>**84.86%**<br>84.02% | 12.30%<br>**41.82%**<br>35.93% |
| **Boards / Photos** (`board_vqa`) | `docling-rapidocr`<br>`docling-ndlocr`<br>**`api-ndlocr-direct`** | 69.21%<br>58.88%<br>**70.80%** | 66.80%<br>57.12%<br>**75.98%** | 42.08%<br>43.33%<br>**55.58%** |
| **Real Receipts** (`receipts_real`) | `docling-rapidocr`<br>`docling-ndlocr`<br>**`api-ndlocr-direct`** | 82.92%<br>79.67%<br>**95.21%** | 62.14%<br>60.95%<br>**68.40%** | **30.98%**<br>30.48%<br>24.22% |

---

## 4. Key Implementation Decisions & Known Limitations

- **`OcrMode.FULL_PAGE` by default**: Prevents text drops at crop boundaries (improved ③ from 84.80% to 98.53%).
- **Automatic Payload Compression (`413` Prevention)**: `NdlOcrModel` encodes images under 8MB via `PNG → JPEG(q=92) → stepwise resized JPEG` and scales returned bounding boxes by `self.scale * resize_ratio`, preventing `413 Content Too Large` errors against `api-ndlocr-lite`'s 10MB limit.
- **SSRF Protection**: `DOCLING_NDLOCR_ENDPOINT` is configured exclusively via server-side environment variables and is never accepted as an API form parameter.
- **Limitations**: Benchmarks were measured single-threaded on CPU; high-concurrency throughput under `DOCLING_MAX_WORKERS > 1` and `isVertical`-aware reading order adjustment remain future work.
