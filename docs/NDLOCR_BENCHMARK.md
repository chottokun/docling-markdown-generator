# NDLOCR-Lite (`--ocr-engine ndlocr`) 日本語OCRベンチマーク・設計分析

Language: [日本語](NDLOCR_BENCHMARK.md) | [English](en/NDLOCR_BENCHMARK.md)

`docling-markdown-generator` に [api-ndlocr-lite](https://github.com/chottokun/api-ndlocr-lite) を外部 OCR プラグイン（`ocr_engine="ndlocr"`）として組み込んだ際の、**合成PDF 6種** および **公開実画像データセット 30枚** による比較検証結果、設計判断、および運用上の使い分けガイドです。

---

## 1. エグゼクティブサマリー（使い分けの結論）

| 対象ドキュメントの性質 | 推奨構成 | 理由（ベンチマーク根拠） |
| :--- | :--- | :--- |
| **横書きビジネス文書・2段組・複数表・手書き混在 PDF** | **`docling-markdown-generator --ocr-engine ndlocr`** | Docling の `TableFormer` で表構造を維持しつつ、RapidOCR の簡体字化け（`資產`等）を抑止。2段組 99.73%、複数表 100.00%、手書き行完全一致率で RapidOCR の約 3.4 倍（41.82% vs 12.30%）かつ CPU 処理も高速。 |
| **レシート・看板・広行間の縦書き書籍／公文書** | **`api-ndlocr-lite` (`/v1/ocr`) を直接利用** | Docling 本体の `LayoutModel` は背景付き写真・レシートを図版（Picture）と誤判定する場合があり、`ReadingOrderModel` も広行間の縦書き列を左→右へ逆順配置するため、Docling 非経由の方が安定（実レシート 95.21%、広行間縦書き 97.46%）。 |
| **現代の記号（`㎡`, `¥`, `〒`）や英数字の厳密転記が最優先** | **`rapidocr` または `DOCLING_PIPELINE=vlm`** | NDLOCR-Lite は全半角の揺れ（`（）：` → `():`）や特殊単位・記号の誤認がわずかに残る。 |

---

## 2. ベンチマーク①：構造化 PDF 比較（合成疑似スキャン 6種）

### 2.1 テストデータセット仕様
再現性と観点別評価のため、Python（`Pillow` + `Noto Sans CJK JP` / `Noto Serif CJK JP`）で生成した **テキスト埋め込みなしの疑似スキャン PDF 6種（各 1 ページ）** を使用しました。

| ID / テスト文書 | 正解文字数 | 解像度 / サイズ | 構成・劣化条件 |
| :--- | :---: | :---: | :--- |
| **① `01_horizontal_table`** | 427文字 | 200 DPI (`1654×2339`) | 報告書風の横書き本文＋4列×5行の罫線表＋旧字体 (`國・學・櫻`)・単位記号 (`㎡・℃・〒`) |
| **② `02_vertical_novel`** | 154文字 | 200 DPI (`1654×2339`) | 『吾輩は猫である』冒頭の縦書き10列（標準行間: 列間隔 `110px`） |
| **③ `03_lowres_tilted`** | 208文字 | 120 DPI (`992×1403`) | 請求書風テキスト（英数字・`¥`・`〒`含む）＋ **1.8度回転 + GaussianBlur (`radius=0.5`) + ノイズ 1,500点** |
| **④ `04_two_column_academic`** | 378文字 | 200 DPI (`1654×2339`) | 技術論文風の左右2段組（各段10行、見出し・箇条書き・英字混在） |
| **⑤ `05_old_kanji_vertical`** | 118文字 | 200 DPI (`1654×2339`) | 旧字体・異体字 (`國・學・櫻・圖・藏・文獻・舊來・體`) 混在の縦書き公文書風6列（**広行間: 列間隔 `130px`**） |
| **⑥ `06_dense_multi_table`** | 255文字 | 200 DPI (`1654×2339`) | 20px 小文字を含む 5列×4行の罫線表×2個（予算執行表＋保守契約一覧） |

### 2.2 計測条件・結果（CPU環境・ウォームアップ後）
各セルは **NFKC正規化後一致率 / Raw厳密一致率 (1ページ処理時間)** です。`docling-ndlocr` は `OcrMode.FULL_PAGE`・`rich_markdown=false`・`table_structure=false` で実行しました。

| テスト文書 | `docling-rapidocr` | `docling-ndlocr` | `docling-ndlocr-inc` (異体字包摂ON) | `api-ndlocr-direct` |
| :--- | :---: | :---: | :---: | :---: |
| **① 横書き＋表** | 99.07% / 97.19% (9.92s) | **98.83% / 95.55% (6.38s)** | 97.90% / 94.61% (6.23s) | 16.78% / 12.88% ※1 (4.24s) |
| **② 縦書き（標準行間）** | 9.74% / 9.74% (3.12s) | **97.40% / 97.40% (3.81s)** | **97.40% / 97.40% (3.62s)** | **97.40% / 97.40% (2.34s)** |
| **③ 低解像度・傾き＋ノイズ** | **99.02% / 94.12% (2.78s)** | 98.53% / 90.69% (4.20s) | 98.04% / 90.20% (3.84s) | 96.08% / 88.24% (2.62s) |
| **④ 2段組技術文書** | 98.67% / 96.82% (7.03s) | **99.73% / 97.61% (4.47s)** | **99.73% / 97.61% (4.38s)** | 99.47% / 97.35% (2.90s) |
| **⑤ 縦書き＋旧字体（広行間）** | 11.02% / 11.02% (2.81s) | 11.02% / 11.02% ※2 (3.69s) | 11.02% / 11.02% ※2 (3.52s) | **97.46% / 97.46% (2.12s)** |
| **⑥ 高密度小文字・複数表** | 99.61% / 99.61% (11.45s) | **100.00% / 100.00% (7.82s)** | **100.00% / 100.00% (7.88s)** | -156.08% / -156.08% ※1 (4.84s) |

- ※1 `api-ndlocr-direct` は `TableCenterNet` の列過剰分割により表セルが重複出力されたため CER ベース精度が低下しました。`docling-ndlocr` では Docling 側の `TableFormer` が表構造化を担うため、①（5行）・⑥（計8行）とも重複なく正確にテーブル化されました。
- ※2 ⑤の `docling-ndlocr` は文字認識自体は 97.46% 正確でしたが、広行間の縦書き列を Docling 本体の `ReadingOrderModel` が左→右へ並べ替えました。

---

## 3. ベンチマーク②：公開実画像データセット比較（3ドメイン計30枚）

合成データのバイアスを検証するため、Hugging Face 上の公開実画像データセットから各 10 枚（計 30 枚）を抽出して比較しました。

### 3.1 使用データセットと評価指標
- **[llm-jp/jawildtext](https://huggingface.co/datasets/llm-jp/jawildtext)**: `handwriting_ocr`（日本語手書き文書 10枚）、`board_vqa`（看板・掲示物・パッケージ写真 10枚）
- **[IngCrowd/japanese-receipts-detailed](https://huggingface.co/datasets/IngCrowd/japanese-receipts-detailed)**: 日本の実レシート画像（10枚、CC BY-NC 4.0）
- **評価指標**: 読み順差異や部分アノテーションの影響を受けない **文字網羅率（Character Recall, NFKC）**、**F1 スコア**、**行・項目単位の完全一致率（Token Recall）**

### 3.2 実画像 30 枚の結果（413 回避修正後・全件成功）

| ドメイン (各10枚) | エンジン | 文字網羅率 (Recall) | F1 スコア | 行完全一致率 (Token Recall) | 所見 |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **手書き文書**<br>(`handwriting_ocr`) | `docling-rapidocr`<br>**`docling-ndlocr`**<br>`api-ndlocr-direct` | 83.84%<br>**85.06%**<br>84.54% | 84.41%<br>**84.86%**<br>84.02% | 12.30%<br>**41.82%**<br>35.93% | **`ndlocr` が全指標でトップ**。RapidOCR は細かな誤字で行一致が崩れやすい。 |
| **看板・掲示物**<br>(`board_vqa`) | `docling-rapidocr`<br>`docling-ndlocr`<br>**`api-ndlocr-direct`** | 69.21%<br>58.88%<br>**70.80%** | 66.80%<br>57.12%<br>**75.98%** | 42.08%<br>43.33%<br>**55.58%** | 写真的レイアウト（`board_0004`等）は Docling の図版判定で脱落しやすい。 |
| **実レシート**<br>(`receipts_real`) | `docling-rapidocr`<br>`docling-ndlocr`<br>**`api-ndlocr-direct`** | 82.92%<br>79.67%<br>**95.21%** | 62.14%<br>60.95%<br>**68.40%** | **30.98%**<br>30.48%<br>24.22% | Docling 系は 2 枚（`receipt_00/01`）で図版誤判定。`direct` は全 10 枚で 90〜97% 安定。 |

---

## 4. 検証から得られた設計判断と実装上の対策

1. **`OcrMode.FULL_PAGE` をデフォルト化**:
   - Docling の領域クロップ単位で OCR を呼ぶと、境界付近で文字が欠落するケース（③で 84.80% まで低下）があったため、ページ全体を一括送信する `OcrMode.FULL_PAGE`（98.53%）を既定にしました。
2. **高解像度画像での `413 Content Too Large` 回避**:
   - 初回の実画像 30 枚計測で、`scale=3.0` の PNG が `api-ndlocr-lite` の `MAX_IMAGE_SIZE`（10MB）を超過して 7 件が 413 エラーとなる問題を発見しました。
   - `NdlOcrModel` に `_encode_image_within_limit()`（8MB 超時は PNG → JPEG(q=92) → 段階縮小 JPEG へ自動フォールバックし、縮小率 `resize_ratio` を座標スケールに反映）を組み込み、30 枚全件成功を確認しました。
3. **SSRF 防止のための接続先固定**:
   - FastAPI `/convert/` の Form パラメータからは `ocr_engine` のみを受け付け、接続先 URL（`DOCLING_NDLOCR_ENDPOINT`）はサーバー側環境変数のみで制御する設計としています。

---

## 5. 批判的振り返り・残存課題

- **計測の限界**: 本ベンチマークは CPU 環境・単発実行での計測です。GPU 環境や `DOCLING_MAX_WORKERS > 1` による並列リクエスト集中時の `api-ndlocr-lite` スループット・タイムアウト耐性は未測定です。
- **記号・英字の揺れ**: NDLOCR-Lite は全角記号の半角化（`：`→`:`、`（）`→`()`）や特殊単位（`㎡`, `℃`, `〒`）・英字（`AI`→`Al`）に弱点が残ります。
- **今後の改善候補**:
  1. `api-ndlocr-lite` が返す `isVertical` フラグを活用し、縦書きページ時の Docling 読み順崩れを緩和できるかの検証。
  2. `ProcessPoolExecutor` 並列実行時の `api-ndlocr-lite` 側キューイング・負荷検証。
