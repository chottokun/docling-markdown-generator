# デプロイメント・ガイド (Deployment Guide)

本サーバーを本番環境やコンテナ環境（Docker / Kubernetes 等）で安定運用するためのガイドです。

---

## 1. 環境変数による設定一覧

すべての設定は環境変数（または `.env` ファイル）で制御できます。

### 1.1 セキュリティ & サーバー基本設定
| 変数名 | デフォルト値 | 説明 |
| :--- | :--- | :--- |
| `DOCLING_API_KEY` | *(未設定)* | 設定した場合、全エンドポイントで `X-API-Key` ヘッダーによる認証が有効になります。 |
| `DOCLING_CORS_ORIGINS` | *(空)* | 許可するCORSオリジンのカンマ区切りリスト（例: `http://localhost:3000,https://example.com`）。 |
| `DOCLING_MAX_UPLOAD_SIZE` | `20971520` | 最大アップロードサイズ（バイト単位）。デフォルトは20MB。 |
| `DOCLING_RATE_LIMIT_REQUESTS`| `5` | IPアドレスごとの最大許可リクエスト数（レートリミット）。 |
| `DOCLING_RATE_LIMIT_WINDOW`  | `60` | レートリミットの計測ウィンドウ（秒数）。 |
| `DOCLING_TRUSTED_PROXIES`    | *(空)* | 信頼するリバースプロキシのIP/CIDR（IPスプーフィング対策用）。 |
| `DOCLING_MAX_WORKERS`        | `2` | 独立した子プロセス（ProcessPoolExecutor）のワーカープロセス数。 |
| `DOCLING_UPLOAD_DIR`         | `uploads` | アップロードされたファイルの一時保存先（コンテナ内: `/app/data/uploads`）。 |
| `DOCLING_OUTPUT_DIR`         | `output` | 変換済みファイルの保存先（コンテナ内: `/app/data/output`）。 |
| `DOCLING_ALLOW_ABSOLUTE_OUTPUT_DIR` | `False` | 出力先ディレクトリとしてCWD外の絶対パスを許可するかどうか（パストラバーサル・システム領域保護のためデフォルトは無効）。 |

### 1.2 Docling 変換パイプライン & ハードウェア設定
| 変数名 | デフォルト値 | 説明 |
| :--- | :--- | :--- |
| `DOCLING_USE_GPU` | `True` | GPU（CUDA）アクセラレーションの利用制御。`False` で強制CPUモード。非対応GPU環境では自動でCPUにフォールバックします。 |
| `DOCLING_NUM_THREADS` | `4` | CPU/GPU前処理等で使用される演算スレッド数。 |
| `DOCLING_CUDA_FLASH_ATTENTION` | `False` | サポートされているハイエンドGPUでFlashAttention2を有効化（推論高速化・VRAM節約）。 |
| `DOCLING_DO_OCR` | `True` | OCR（光学文字認識）を有効にする。 |
| `DOCLING_OCR_ENGINE` | `auto` | 使用する OCR エンジン（`auto`, `rapidocr`, `easyocr`, `tesseract`, `ndlocr`）。 |
| `DOCLING_OCR_LANG` | *(空)* | カンマ区切りの OCR 言語コード（例: `iso:ja`）。 |
| `DOCLING_NDLOCR_ENDPOINT` | `http://localhost:8001/v1/ocr` | `DOCLING_OCR_ENGINE=ndlocr` 時の [api-ndlocr-lite](https://github.com/chottokun/api-ndlocr-lite) 接続先 URL（Docker コンテナからホスト側へ接続する場合は `http://host.docker.internal:8001/v1/ocr`）。 |
| `DOCLING_NDLOCR_TIMEOUT` | `60.0` | NDLOCR API リクエストのタイムアウト秒数。 |
| `DOCLING_NDLOCR_CHARACTER_INCLUSION` | `False` | NDLOCR の異体字包摂（旧字体→新字体変換）の有効化。 |
| `DOCLING_DO_FORMULA` | `True` | 数式（LaTeX）の抽出・認識を有効にする。 |
| `DOCLING_DO_CHART` | `False` | 図表（チャート/グラフ）の抽出と解析を有効にする。 |
| `DOCLING_DO_CODE` | `False` | ソースコードブロックの高度な認識を有効にする。 |
| `DOCLING_TABLE_FORMAT` | `html` | テーブルの出力形式（`html`, `markdown`, `csv`, `tsv`）。 |
| `IMAGE_RESOLUTION_SCALE` | `2.0` | 抽出される画像の解像度倍率（大きいほど高画質）。 |
| `DOCLING_INCLUDE_PAGE_BREAKS` | `False` | Markdown内に `<!-- PAGE_BREAK: Page N -->` を出力（RAGチャンキング用）。 |
| `DOCLING_INCLUDE_KV_EXTRACTION` | `False` | YAMLヘッダー部に重要情報（KV抽出）を出力。 |
| `DOCLING_MATH_INLINE_DELIM` | `auto` | インライン数式のデリミタ（例: `$`, `\(`, `auto`）。 |
| `DOCLING_MATH_BLOCK_DELIM` | `auto` | ブロック数式のデリミタ（例: `$$`, `\[`, `auto`）。 |
| `DOCLING_MATH_BLOCK_NEWLINE` | `auto` | ブロック数式前後の改行制御（`auto`, `true`, `false`）。 |

### 1.3 VLM (Vision Language Model) / LLM 画像キャプション生成設定
| 変数名 | デフォルト値 | 説明 |
| :--- | :--- | :--- |
| `DOCLING_VLM_ENABLED` | `False` | **【重要】デフォルト無効**。`True` に設定した場合のみ画像・図表のVLMキャプション生成を実行。 |
| `DOCLING_VLM_PROVIDER` | `ollama` | 利用するプロバイダ（`ollama`, `openai`, `vllm`, `llama.cpp`, `google`, `gemini`, `anthropic`）。 |
| `DOCLING_VLM_API_KEY` | *(空)* | 各種プロバイダのAPIキー（OpenAI / Anthropic / Google / 認証付きOpenAI互換サーバー）。 |
| `DOCLING_VLM_MODEL` | `qwen2-vl:2b` | 利用するモデル名（例: `gpt-4o-mini`, `gemini-1.5-flash`, `qwen2-vl:2b` 等）。 |
| `DOCLING_VLM_ENDPOINT` | `http://localhost:11434` | APIエンドポイントURL。 |
| `DOCLING_VLM_PROMPT` | （画像説明指示文） | VLMへ送信するキャプション生成用日本語プロンプト。 |
| `DOCLING_VLM_MAX_CONCURRENT` | `5` | 同時リクエスト数のセマフォ流量制限値。 |

---

## 2. VLM プロバイダ別設定例

### 2.1 ホストPC上の Ollama
ホストマシンや別サーバーで起動している Ollama を利用する場合の設定です。APIキーは不要（空欄）です。
```bash
DOCLING_VLM_ENABLED=True
DOCLING_VLM_PROVIDER=ollama
DOCLING_VLM_MODEL=qwen2-vl:2b
DOCLING_VLM_API_KEY=  # APIキー不要（空欄）
# Base URL / エンドポイント:
# - DockerコンテナからホストPCのOllamaへ接続する場合:
DOCLING_VLM_ENDPOINT=http://host.docker.internal:11434
# - ローカルPython (CLI等) から直接接続する場合:
# DOCLING_VLM_ENDPOINT=http://localhost:11434
```

### 2.2 ローカルの OpenAI 互換推論サーバー（vLLM / llama.cpp / LM Studio / LocalAI / LiteLLM 等）
ローカルPCや社内サーバーの OpenAI 互換 API を利用する場合の設定です。認証不要な環境ではAPIキーは空欄で構いません。
```bash
DOCLING_VLM_ENABLED=True
DOCLING_VLM_PROVIDER=openai  # または vllm / llama.cpp
DOCLING_VLM_MODEL=Qwen/Qwen2-VL-7B-Instruct
DOCLING_VLM_API_KEY=  # 認証不要な場合は空欄（認証付きの場合はキーを指定）
# Base URL / エンドポイント:
# - Dockerコンテナからアクセスする場合:
DOCLING_VLM_ENDPOINT=http://host.docker.internal:8000/v1
# （LM Studio の場合は http://host.docker.internal:1234/v1 など）
# - ローカルPythonからアクセスする場合:
# DOCLING_VLM_ENDPOINT=http://localhost:8000/v1
```

### 2.3 クラウド OpenAI (GPT-4o mini 等)
```bash
DOCLING_VLM_ENABLED=True
DOCLING_VLM_PROVIDER=openai
DOCLING_VLM_API_KEY=sk-proj-xxxxxxxxxxxxxxxxxxxx
DOCLING_VLM_MODEL=gpt-4o-mini
DOCLING_VLM_ENDPOINT=https://api.openai.com/v1
```

### 2.4 Google Gemini (gemini-1.5-flash 等)
```bash
DOCLING_VLM_ENABLED=True
DOCLING_VLM_PROVIDER=google
DOCLING_VLM_API_KEY=AIzaSyxxxxxxxxxxxxxxxxxxxx
DOCLING_VLM_MODEL=gemini-1.5-flash
DOCLING_VLM_ENDPOINT=https://generativelanguage.googleapis.com
```

### 2.5 Anthropic Claude (Claude 3.5 Sonnet 等)
```bash
DOCLING_VLM_ENABLED=True
DOCLING_VLM_PROVIDER=anthropic
DOCLING_VLM_API_KEY=sk-ant-api03-xxxxxxxxxxxx
DOCLING_VLM_MODEL=claude-3-5-sonnet-20241022
DOCLING_VLM_ENDPOINT=https://api.anthropic.com
```

---

## 3. Docker Compose による運用

本リポジトリは `docling-server` 単独のコンテナ構成となっており、Ollama等の外部モデルサーバーは内包していません。

### 3.1 起動手順
```bash
# 設定ファイルの準備
cp .env.example .env

# 起動（バックグラウンド実行）
docker compose up -d --build
```
- APIサーバー: `http://localhost:8090` (コンテナ内ポート 8000 をホストの 8090 へ転送)

### 3.2 CPU のみでビルド・起動したい場合
Dockerfile のビルド引数 `TARGET_DEVICE=cpu` を指定します。
```bash
docker build --build-arg TARGET_DEVICE=cpu -t docling-server-cpu .
```

---

## 4. ヘルスチェックとログ監視

### ヘルスチェック
サーバーが正常にリクエストを受け付けられるか確認します。
```bash
curl -f http://localhost:8090/ || exit 1
```

### ログ監視
```bash
docker compose logs -f docling-server
```

---

## 5. ストレージ管理

変換されたファイルは `DOCLING_OUTPUT_DIR`（コンテナ内 `/app/data/output`）に蓄積されます。
定期的なクリーンアップ（例: 24時間以上経過したディレクトリの削除）を行う cron ジョブやサイドカーコンテナの運用を推奨します。

```bash
# 24時間以上経過した出力ファイルを削除する例
find /path/to/data/output/* -type d -ctime +1 -exec rm -rf {} +
```

---

## 6. モデルの事前ダウンロードとホスト側キャッシュ永続化

### 6.1 ホスト側キャッシュ (`.cache_models`) の利用（推奨）
Docling の各種モデル（Layout解析、TableFormer、OCR、数式・コード解析、VLM等）は、ホスト側の `.cache_models/` ディレクトリに事前に一括ダウンロードして永続化することを推奨します。

```bash
# 標準モデル群（Layout, TableFormer, CodeFormula, RapidOCR, EasyOCR 等）をダウンロード
uv run python scripts/download_models.py

# すべての利用可能モデル（VLM等含む）をダウンロード
uv run python scripts/download_models.py --all

# 特定のモデルのみダウンロード
uv run python scripts/download_models.py -m layout tableformer rapidocr
```

### 6.2 Docker ボリュームマウントによる共有
- `docker-compose.yml` でホストの `./.cache_models` がコンテナ内の `/app/data/models` に自動マウントされます。
- 環境変数 `DOCLING_ARTIFACTS_PATH=/app/data/models`、`HF_HOME=/app/data/models`、`DOCLING_CACHE_DIR=/app/data` が設定されているため、ホスト側で一度ダウンロードしたモデルはコンテナ起動時にも再ダウンロードなしで即時利用されます。
- ローカル Python 実行環境（`uv run`）やテスト実行時も、`.cache_models` が存在すれば自動的にロードされるため、開発効率とテスト速度が大幅に向上します。

### 6.3 LibreOffice による Office 文書・ベクター画像・チャートレンダリング
- Docker イメージには `libreoffice-nogui` および `fonts-noto-cjk`, `fonts-liberation` が標準インストールされています。
- DOCX, PPTX, XLSX 内の EMF/WMF ベクター画像が高解像度で自動ラスタライズされ、ネイティブチャートの画像抽出も高品質に行われます。
- 日本語フォント（Noto Sans CJK JP）が完備されているため、Office 文書内の日本語テキスト変換で文字化けが発生しません。

---

## 7. Prometheus & 運用監視

本サーバーは `/metrics` エンドポイントで Prometheus 形式のメトリクスを自動公開します。

### 7.1 Prometheus 設定例 (`prometheus.yml`)
```yaml
scrape_configs:
  - job_name: 'docling-markdown-generator'
    scrape_interval: 15s
    static_configs:
      - targets: ['localhost:8090']
```

### 7.2 主要監視項目
- **リクエスト数 & 成功率**: `sum(rate(docling_conversions_total[5m])) by (status)`
- **処理レイテンシ (95パーセンタイル)**: `histogram_quantile(0.95, sum(rate(docling_conversion_duration_seconds_bucket[5m])) by (le))`
- **アクティブ変換プロセス数**: `docling_active_conversions`
- **VLMリトライ発生率**: `sum(rate(docling_vlm_retry_total[5m]))`

---

## 8. コンテナ E2E 動作検証手順

本番コンテナのビルドおよび起動後、同梱されている E2E 検証スクリプトを実行して全エンドポイントの疎通・変換・ダウンロード・メトリクスを自動検証できます。

```bash
# 1. コンテナの起動
docker compose up -d --build

# 2. E2E 検証スクリプトの実行
uv run python tests/e2e_docker_check.py
```

---

## 9. トラブルシューティング

| 症状 | 原因 | 対処法 |
| :--- | :--- | :--- |
| `GPU compute capability is less than required 7.5. Falling back to CPU.` | 古い世代のGPU (Pascal等) が検出された | 正常な動作です。自動的にCPUモードで安全に継続処理されます。 |
| `Payload Too Large` (413) | ファイルサイズが上限を超過 | `.env` の `DOCLING_MAX_UPLOAD_SIZE`（バイト）の値を引き上げてください。 |
| `Too Many Requests` (429) | レートリミット制限に到達 | `DOCLING_RATE_LIMIT_REQUESTS` の値を増やすか、クライアント側でリトライ間隔を設けてください。 |
| 初回リクエストがタイムアウトする | 初回モデルダウンロードに時間がかかっている | クライアント側のタイムアウト値を延長するか、`6.3` の事前ウォームアップコマンドを実行してください。 |
| VLM画像説明が付与されない | `DOCLING_VLM_ENABLED=False` になっている | `.env` で `DOCLING_VLM_ENABLED=True` を設定し、適切なエンドポイント/APIキーを指定してください。 |

