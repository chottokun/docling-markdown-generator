# Docling Markdown Generator

Language: [English](README_EN.md) | [日本語](README.md)

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688.svg)](https://fastapi.tiangolo.com)
[![Docling](https://img.shields.io/badge/Docling-2.x-orange.svg)](https://docling-project.github.io/docling/)
[![PyTorch](https://img.shields.io/badge/PyTorch-CUDA%2012.4-EE4C2C.svg)](https://pytorch.org/)

Docling（v2.x）を基盤とした、**RAG（Retrieval-Augmented Generation）およびLLM解析に最適化された構造化Markdown変換エンジン**です。
PDF、Word（DOCX）、PowerPoint（PPTX）、Excel（XLSX）、HTML等から、高精度なMarkdown、抽出画像アセット、LaTeX数式、およびHTML構造化テーブルを生成します。

本プロジェクトは、単なるラッパーを超え、エンタープライズでの本番運用に耐えうる**高並行性、耐障害性（GPU/CPU自動フォールバック）、セキュリティ多層防御、およびPrometheus観測性**を備えています。

---

## 📌 目次
1. [アーキテクチャ概要](#-アーキテクチャ概要)
2. [主な特徴](#-主な特徴)
3. [クイックスタート](#-クイックスタート)
   - [CLIでの利用](#1-cliでの利用)
   - [FastAPI サーバーでの利用 (Docker)](#2-fastapi-サーバーでの利用-docker)
   - [Pythonライブラリとしての利用](#3-pythonライブラリとしての利用)
4. [CLI オプション一覧](#-cli-オプション一覧)
5. [技術ドキュメント](#-技術ドキュメント)
6. [テストと検証](#-テストと検証)
7. [ライセンス](#-ライセンス)

---

## 🏗 アーキテクチャ概要

```mermaid
flowchart TD
    Client["Client / User"] -->|Upload / CLI| Gateway["Entrypoint (CLI / FastAPI)"]
    
    subgraph "FastAPI Server Layer"
        Gateway --> Auth["API Key Auth & IP Rate Limiter"]
        Auth --> Spool["Streaming I/O Spooling (aiofiles)"]
        Spool --> DynamicSem["Dynamic Memory-Aware Semaphore"]
    end

    subgraph "Execution & Process Isolation"
        DynamicSem --> Pool["ProcessPoolExecutor (spawn)"]
        Pool --> Worker["Worker Process"]
        Worker --> ModelPool["ThreadSafeModelPool (LRU Cache)"]
    end

    subgraph "Hardware & Acceleration"
        ModelPool --> CudaCheck{"is_cuda_compatible()?<br>(CC >= 7.5 & Tensor Probe)"}
        CudaCheck -->|Yes| GPU["CUDA 12.4 Acceleration<br>(FlashAttention2)"]
        CudaCheck -->|No / Unsupported| CPU["CPU Automatic Fallback<br>(Multi-threading)"]
    end

    subgraph "Docling Pipeline & Serializers"
        GPU --> DoclingCore["Docling Pipeline (Layout / OCR / TableFormer)"]
        CPU --> DoclingCore
        DoclingCore --> SerPic["CustomPictureSerializer<br>(VLM Caption Prefetching)"]
        DoclingCore --> SerMath["EnhancedTextSerializer<br>(LaTeX Delimiter & Newline Logic)"]
        DoclingCore --> SerTable["HTMLTableSerializer<br>(colspan / rowspan Preservation)"]
    end

    subgraph "Observability & Output"
        SerPic --> Artifacts["Markdown (.md) & Images (/images)"]
        SerMath --> Artifacts
        SerTable --> Artifacts
        Gateway -.-> Metrics["Prometheus Metrics (/metrics)"]
    end
```

---

## 🌟 主な特徴

### 1. 高速並列化 & スケーラビリティ
- **ProcessPoolExecutor (`spawn`)**: PythonのGIL制約を排除し、マルチコアを活かしたマルチプロセス並列変換を実行。
- **メモリ適応型動的セマフォ (`get_dynamic_semaphore_limit`)**: `psutil` により空きRAM容量を常時追跡し、同時並列実行数を動的制御してOOMクラッシュを防止。
- **スレッドセーフ LRU モデルプール (`ThreadSafeModelPool`)**: 重いモデルインスタンスをキャッシュし、リクエストごとの無駄な初期化オーバーヘッドを完全排除。

### 2. ハードウェア自動フォールバック
- **動的GPU検証 (`is_cuda_compatible()`)**: 起動時にリアルテンソル演算を行い、Compute Capability >= 7.5 を検証。旧世代GPUや非GPU環境では**自動的かつ安全にCPUモードへフォールバック**します。

### 3. RAG最適化シリアライザー
- **LaTeX数式インテリジェント制御**: 数式の複雑さやドキュメント形式に応じたデリミタ自動選択（`$` / `$$` / `\(` / `\[`）と改行制御（`math_block_newline`）。
- **セル結合を完全再現する HTML Table**: 複雑なマトリクス表や結合セルを `colspan` / `rowspan` 付きの HTML `<table>` で保持。
- **マルチプロバイダ VLM 連携**: Ollama, OpenAI, Google Gemini, Anthropic, vLLM 等に対応し、ドキュメント内の図表に対して非同期並列で日本語キャプションを自動生成。指数バックオフ付きリトライ機能（429/503耐性）を内蔵。

### 4. セキュリティ多層防御 & 観測性
- **Path Traversal 防止**: 入出力パスおよびダウンロードIDの厳格なサンドボックス検証。
- **大容量アップロード DoS 対策**: `aiofiles` によるストリーミング保存とサイズ制限。
- **Prometheus メトリクス (`/metrics`)**: 変換成否、レイテンシ、アクティブプロセス数、VLMリトライ回数を標準公開。

---

## 🚀 クイックスタート

### 開発環境のセットアップ

```bash
# 依存関係のインストール（uvを利用）
uv sync --extra test
```

### 1. モデルの事前ダウンロード (推奨: ホスト側キャッシュ `.cache_models`)
Doclingの各モデル（Layout解析、TableFormer、OCR、数式・コード認識など）をホスト側の `.cache_models/` に事前ダウンロードしておくことで、**ローカル開発（`uv run`）、テスト、Dockerコンテナ実行のすべてで共通キャッシュを利用でき、オフラインかつ高速**に変換できます。

```bash
# 標準モデル一式を .cache_models にダウンロード
uv run python scripts/download_models.py

# すべての利用可能モデル（VLM等含む）をダウンロードする場合
uv run python scripts/download_models.py --all

# 特定のモデルのみ指定してダウンロードする場合
uv run python scripts/download_models.py -m layout tableformer rapidocr

# VLMデフォルトモデル（Granite Docling V2 500M）をダウンロードする場合
uv run python scripts/download_models.py --profile vlm

# HybridChunker 用トークナイザも併せてキャッシュする場合（オフラインチャンク化用）
uv run python scripts/download_models.py --chunk-tokenizer sentence-transformers/all-MiniLM-L6-v2
```

### 2. CLIでの利用

```bash
# 基本的な変換
uv run docling_converter_cli input.pdf -o ./output

# 数式ブロック改行・画像解像度を指定して変換
uv run docling_converter_cli sample.pdf -o ./output --math-block-newline true -s 2.0
```

### 3. FastAPI サーバーでの利用 (Docker)
Docker環境には **LibreOffice (headless)** および **日本語CJKフォント (`fonts-noto-cjk`)** が標準インストールされており、Office文書（DOCX, PPTX, XLSX）内のEMF/WMFベクター画像変換やチャートレンダリングも完全対応しています。ホストの `.cache_models` が自動マウントされます。

```bash
# 1. 環境設定ファイルの作成
cp .env.example .env

# 2. コンテナのビルド & 起動
docker compose up -d --build
```
*APIサーバーは `http://localhost:8090` で待機します。*

```bash
# ドキュメント変換リクエスト
curl -X POST "http://localhost:8090/convert/" \
  -F "file=@sample.pdf" \
  -F "table_format=html" \
  -F "math_block_newline=true"

# Prometheus メトリクス確認
curl "http://localhost:8090/metrics"
```

### 4. Pythonライブラリとしての利用

```python
from pathlib import Path
from docling_lib.converter import PDFConverter, DocumentConversionOptions

options = DocumentConversionOptions(
    output_dir=Path("./output"),
    table_format="html",
    math_block_newline="auto",
    do_ocr=True,
    do_formula=True,
)

converter = PDFConverter(options=options)
result_path = converter.convert_file("sample.pdf")
print(f"Generated Markdown saved to: {result_path}")
```

---

## 🛠 CLI オプション一覧

```bash
uv run docling_converter_cli [OPTIONS] pdf_file
```

| オプション | 短縮形 | デフォルト値 | 説明 |
| :--- | :---: | :---: | :--- |
| `pdf_file` **(必須)** | - | - | 変換対象のファイル（PDF, DOCX, PPTX, XLSX, HTML, LaTeX等） |
| `--output-dir` | `-o` | `output` | 出力先ディレクトリ（相対パスまたは絶対パス） |
| `--image-dir` | - | `images` | 抽出画像の保存ディレクトリ名 |
| `--output-name` | `-n` | `processed_document.md` | 出力 Markdown ファイル名 |
| `--image-scale` | `-s` | `2.0` | 画像抽出解像度倍率（高画質化） |
| `--table-format` | - | `html` | テーブルシリアライズ形式（`html` または `markdown`） |
| `--include-page-breaks` / `--no-include-page-breaks` | - | `False` | ページ境界マーカー（`<!-- PAGE_BREAK: Page N -->`）の出力制御 |
| `--include-kv-extraction` / `--no-include-kv-extraction` | - | `False` | Key Information セクションの注入制御 |
| `--vlm` / `--no-vlm` | - | `False` | VLM 画像キャプション生成の有効化/無効化 |
| `--vlm-provider` | - | `ollama` | VLM プロバイダ（`ollama`, `openai`, `anthropic`, `google`） |
| `--vlm-model` | - | `qwen2-vl:2b` | VLM モデル名 |
| `--vlm-endpoint` | - | `http://localhost:11434` | VLM サービスエンドポイント |
| `--vlm-api-key` | - | - | VLM API キー（平文文字列、`-` で標準入力、`@path` でファイル読み込み） |
| `--vlm-prompt` | - | （日本語プロンプト） | VLM キャプション生成プロンプト |
| `--vlm-max-concurrent` | - | `5` | VLM 並行リクエスト上限数 |
| `--ocr` / `--no-ocr` | - | `True` | OCR の有効化/無効化 |
| `--formula` / `--no-formula` | - | `True` | 数式抽出の有効化/無効化 |
| `--chart` / `--no-chart` | - | `False` | チャート抽出の有効化/無効化 |
| `--code` / `--no-code` | - | `False` | コードエンリッチメントの有効化/無効化 |
| `--num-threads` | - | `4` | CPU スレッド数 |
| `--document-timeout` | - | `120.0` | 文書単位の変換タイムアウト秒数（0以下で無効） |
| `--cuda-flash-attention` / `--no-cuda-flash-attention` | - | `False` | CUDA FlashAttention2 の有効化/無効化 |
| `--artifacts-path` | - | - | ローカルモデルアーティファクトディレクトリのパス |
| `--pipeline` | - | `standard` | 変換パイプライン種別（`standard` または `vlm`、VLMデフォルトは Granite Docling V2 500M） |
| `--heading-hierarchy` / `--no-heading-hierarchy` | - | `True` | 見出し階層（H1〜H6）自動復元の有効化/無効化 |
| `--char-normalization` / `--no-char-normalization` | - | `False` | PDF 文字正規化の有効化/無効化（日本語ダッシュ・マイナス保持のためデフォルト `False`） |
| `--ocr-engine` | - | `auto` | OCR エンジン（`auto`, `rapidocr`, `easyocr`, `tesseract`, `ndlocr`） |
| `--ocr-lang` | - | - | カンマ区切りの OCR 言語コード（例: `ja,en`） |
| `--table-mode` | - | `accurate` | テーブル構造解析モード（`accurate` または `fast`） |
| `--table-cell-matching` / `--no-table-cell-matching` | - | `True` | テーブルセルマッチングの有効化/無効化 |
| `--emit-chunks` / `--no-emit-chunks` | - | `False` | `HybridChunker` による構造化チャンク（`chunks.jsonl`）出力 |
| `--chunk-max-tokens` | - | `512` | チャンク分割時の最大トークン数 |
| `--chunk-tokenizer` | - | - | `HybridChunker` 用 HuggingFace トークナイザ名（任意、`artifacts_path` / `DOCLING_ARTIFACTS_PATH` からのオフライン読込対応） |
| `--math-inline-delim`| - | `auto` | インライン数式デリミタ（`auto`, `$`, `\(` 等） |
| `--math-block-delim` | - | `auto` | ブロック数式デリミタ（`auto`, `$$`, `\[` 等） |
| `--math-block-newline`| - | `auto` | ブロック数式内の改行制御（`auto`, `true`, `false`） |

### 日本語特化 OCR（`ndlocr` オプション）

日本語の横書き文書・2段組・複数表において簡体字化けを抑えたい場合は、外部サーバーの [api-ndlocr-lite](https://github.com/chottokun/api-ndlocr-lite) を OCR エンジンとして選択できます（ベンチマーク詳細は [NDLOCR_BENCHMARK.md](docs/NDLOCR_BENCHMARK.md) を参照）。

```bash
DOCLING_NDLOCR_ENDPOINT=http://localhost:8001/v1/ocr \
  uv run docling_converter_cli input.pdf --ocr-engine ndlocr
```

- **使い分けの目安**: 横書き・2段組・表・手書き混在 PDF は `--ocr-engine ndlocr`（Docling の `TableFormer` による表構造化と併用）が適しています。レシート・看板などの写真画像や広行間の縦書き書籍は、`api-ndlocr-lite` の `/v1/ocr` を直接利用することを推奨します（高解像度画像は 8MB 以下へ自動 JPEG 圧縮・縮小して送信されます）。
- **Docker Compose 一括起動**: 隣接ディレクトリに `api-ndlocr-lite` を配置している場合（または `NDLOCR_CONTEXT` でパス指定）、オーバーライドファイルで一括起動できます：
  ```bash
  docker compose -f docker-compose.yml -f docker-compose.ndlocr.yml up --build
  ```
- **環境変数**: `DOCLING_NDLOCR_ENDPOINT`（既定 `http://localhost:8001/v1/ocr`）、`DOCLING_NDLOCR_TIMEOUT`（既定 `60.0`）、`DOCLING_NDLOCR_CHARACTER_INCLUSION`（異体字包摂、既定 `False`）。

---

## 📖 技術ドキュメント

より詳細な仕様・ガイドラインは `docs/` ディレクトリを参照してください：

- **[API リファレンス (API_REFERENCE.md)](docs/API_REFERENCE.md)** ([English](docs/en/API_REFERENCE.md)): 全エンドポイント仕様、Formパラメータ、エラーコード、各種言語からの利用例。
- **[デプロイメント・ガイド (DEPLOYMENT.md)](docs/DEPLOYMENT.md)** ([English](docs/en/DEPLOYMENT.md)): 環境変数一覧、本番運用、Prometheus監視設定、トラブルシューティング。
- **[テスト・品質保証ガイド (TESTING.md)](docs/TESTING.md)** ([English](docs/en/TESTING.md)): 単体テスト、実データE2E検証、Docker検証、セキュリティ回帰テスト。
- **[Markdown 出力仕様 (MARKDOWN_SPEC.md)](docs/MARKDOWN_SPEC.md)** ([English](docs/en/MARKDOWN_SPEC.md)): YAMLフロントマター、数式・テーブル・画像リンクの構造仕様。
- **[アーキテクチャと機能詳細 (FEATURES.md)](docs/FEATURES.md)** ([English](docs/en/FEATURES.md)): セキュリティ、並列化、VLM非同期プレフェッチの詳細解説。
- **[GPU 加速とテスト (GPU_TESTING.md)](docs/GPU_TESTING.md)** ([English](docs/en/GPU_TESTING.md)): CUDA利用仕様、VRAM管理、自動フォールバック機構。
- **[日本語 OCR ベンチマーク (NDLOCR_BENCHMARK.md)](docs/NDLOCR_BENCHMARK.md)** ([English](docs/en/NDLOCR_BENCHMARK.md)): `rapidocr` vs `ndlocr` の合成PDF・公開実画像30枚ベンチマーク結果と使い分け指針。
- **[変更履歴 (CHANGELOG.md)](CHANGELOG.md)**: バージョンごとの更新履歴。

---

## 🧪 テストと検証

```bash
# 全テストスイートの実行（440+件）
uv run pytest

# 実データによる FastAPI E2E 検証
uv run python tests/e2e_real_api_check.py

# Docker コンテナ向け E2E 検証
uv run python tests/e2e_docker_check.py
```

---

## 📄 ライセンス

本プロジェクトは **MIT License** の下で公開されています。

主要な使用ライブラリおよびライセンス：
- **docling** (v2.x): MIT License
- **docling-core**: MIT License
- **fastapi**: MIT License
- **pytorch (torch)**: BSD-3-Clause License
- **uvicorn**: BSD-3-Clause License
- **httpx**: BSD-3-Clause License
- **aiofiles**: Apache-2.0 License
