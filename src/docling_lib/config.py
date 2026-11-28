import logging
import os
from pathlib import Path

from .utils import parse_math_block_newline

# --- Constants ---
ALLOWED_EXTENSIONS = {
    ".pdf",
    ".docx",
    ".pptx",
    ".xlsx",
    ".html",
    ".htm",
    ".md",
    ".png",
    ".jpg",
    ".jpeg",
    ".tiff",
    ".xbrl",
    ".eml",
    ".msg",
    ".epub",
    ".tex",
    ".vtt",
}
MD_OUTPUT_NAME = "processed_document.md"
IMAGE_DIR_NAME = "images"
IMAGE_RESOLUTION_SCALE = 2.0  # Higher value for better image quality

# Directory configurations
UPLOAD_DIR = Path(os.getenv("DOCLING_UPLOAD_DIR", "uploads"))
OUTPUT_DIR = Path(os.getenv("DOCLING_OUTPUT_DIR", "output"))

# Model cache & artifacts configurations
_default_cache_models_dir = Path(".cache_models").resolve()
_env_artifacts_path = os.getenv("DOCLING_ARTIFACTS_PATH")
DOCLING_ARTIFACTS_PATH: Path | None
if _env_artifacts_path:
    DOCLING_ARTIFACTS_PATH = Path(_env_artifacts_path)
elif _default_cache_models_dir.exists() and _default_cache_models_dir.is_dir():
    DOCLING_ARTIFACTS_PATH = _default_cache_models_dir
else:
    DOCLING_ARTIFACTS_PATH = None

# Security configurations
MAX_UPLOAD_SIZE = int(
    os.getenv("DOCLING_MAX_UPLOAD_SIZE", 20 * 1024 * 1024)
)  # Default 20MB
# Default to empty set for security (must be explicitly configured)
CORS_ORIGINS = set(
    o.strip() for o in os.getenv("DOCLING_CORS_ORIGINS", "").split(",") if o.strip()
)

# Security configurations
DOCLING_ALLOW_ABSOLUTE_OUTPUT_DIR = (
    os.getenv("DOCLING_ALLOW_ABSOLUTE_OUTPUT_DIR", "False").lower() == "true"
)

_raw_dangerous_roots = (
    [
        "/",
        "/bin",
        "/sbin",
        "/usr",
        "/etc",
        "/sys",
        "/proc",
        "/dev",
        "/boot",
        "/root",
        "/var",
        "/run",
        "/lib",
        "/lib64",
        "/opt",
    ]
    if os.name != "nt"
    else [
        os.environ.get("SystemDrive", "C:") + "\\",
        os.environ.get("SystemRoot", "C:\\Windows"),
        os.environ.get("ProgramFiles", "C:\\Program Files"),
        os.environ.get("ProgramFiles(x86)", "C:\\Program Files (x86)"),
    ]
)
DANGEROUS_SYSTEM_ROOTS = {Path(p).resolve() for p in _raw_dangerous_roots}

# API Key for authentication (Optional: if not set, authentication is disabled)
API_KEY = os.getenv("DOCLING_API_KEY")

# Rate limiting configurations
RATE_LIMIT_REQUESTS = int(os.getenv("DOCLING_RATE_LIMIT_REQUESTS", "5"))
RATE_LIMIT_WINDOW = int(os.getenv("DOCLING_RATE_LIMIT_WINDOW", "60"))
# Trusted proxies list for rate limiting IP headers (e.g. "127.0.0.1, 10.0.0.0/8, *")
TRUSTED_PROXIES = tuple(
    p.strip() for p in os.getenv("DOCLING_TRUSTED_PROXIES", "").split(",") if p.strip()
)

# Multi-process parallelization config
DOCLING_MAX_WORKERS = int(os.getenv("DOCLING_MAX_WORKERS", "2"))

# Docling v2.x Pipeline options
DO_FORMULA = os.getenv("DOCLING_DO_FORMULA", "True").lower() == "true"
DO_OCR = os.getenv("DOCLING_DO_OCR", "True").lower() == "true"
DO_CHART = os.getenv("DOCLING_DO_CHART", "False").lower() == "true"
DO_CODE = os.getenv("DOCLING_DO_CODE", "False").lower() == "true"
USE_GPU = os.getenv("DOCLING_USE_GPU", "True").lower() == "true"
DOCLING_NUM_THREADS = int(os.getenv("DOCLING_NUM_THREADS", "4"))
DOCLING_DOCUMENT_TIMEOUT = float(os.getenv("DOCLING_DOCUMENT_TIMEOUT", "120.0"))
DOCLING_CUDA_FLASH_ATTENTION = (
    os.getenv("DOCLING_CUDA_FLASH_ATTENTION", "False").lower() == "true"
)
DOCLING_HEADING_HIERARCHY = (
    os.getenv("DOCLING_HEADING_HIERARCHY", "True").lower() == "true"
)
DOCLING_CHAR_NORMALIZATION = (
    os.getenv("DOCLING_CHAR_NORMALIZATION", "False").lower() == "true"
)
DOCLING_OCR_ENGINE = os.getenv("DOCLING_OCR_ENGINE", "auto").strip().lower()
DOCLING_OCR_LANG = tuple(
    lang.strip() for lang in os.getenv("DOCLING_OCR_LANG", "").split(",") if lang.strip()
)
DOCLING_NDLOCR_ENDPOINT = os.getenv(
    "DOCLING_NDLOCR_ENDPOINT", "http://localhost:8001/v1/ocr"
).strip()
DOCLING_NDLOCR_TIMEOUT = float(os.getenv("DOCLING_NDLOCR_TIMEOUT", "60.0"))
DOCLING_NDLOCR_CHARACTER_INCLUSION = (
    os.getenv("DOCLING_NDLOCR_CHARACTER_INCLUSION", "False").lower() == "true"
)
DOCLING_TABLE_MODE = os.getenv("DOCLING_TABLE_MODE", "accurate").strip().lower()
DOCLING_TABLE_CELL_MATCHING = (
    os.getenv("DOCLING_TABLE_CELL_MATCHING", "True").lower() == "true"
)
DOCLING_EMIT_CHUNKS = os.getenv("DOCLING_EMIT_CHUNKS", "False").lower() == "true"
DOCLING_CHUNK_MAX_TOKENS = int(os.getenv("DOCLING_CHUNK_MAX_TOKENS", "512"))
DOCLING_CHUNK_TOKENIZER = os.getenv("DOCLING_CHUNK_TOKENIZER", "")
DOCLING_PIPELINE = os.getenv("DOCLING_PIPELINE", "standard").strip().lower()

# New configurations for Ollama, Page Break and Table format
DOCLING_TABLE_FORMAT = os.getenv("DOCLING_TABLE_FORMAT", "html")
DOCLING_VLM_ENABLED = os.getenv("DOCLING_VLM_ENABLED", "False").lower() == "true"
DOCLING_VLM_PROVIDER = os.getenv("DOCLING_VLM_PROVIDER", "ollama")
DOCLING_VLM_API_KEY = os.getenv("DOCLING_VLM_API_KEY", "")
DOCLING_VLM_MODEL = os.getenv("DOCLING_VLM_MODEL", "qwen2-vl:2b")
DOCLING_VLM_ENDPOINT = os.getenv("DOCLING_VLM_ENDPOINT", "http://localhost:11434")
DOCLING_VLM_PROMPT = os.getenv(
    "DOCLING_VLM_PROMPT",
    "この画像の概要を1〜2文程度で簡潔に日本語で説明してください。なお、グラフや図表の場合は主要な数値や傾向（増減・ピークなど）を含めて説明してください。",
)
DOCLING_VLM_MAX_CONCURRENT = int(os.getenv("DOCLING_VLM_MAX_CONCURRENT", "5"))
DOCLING_INCLUDE_PAGE_BREAKS = (
    os.getenv("DOCLING_INCLUDE_PAGE_BREAKS", "False").lower() == "true"
)
DOCLING_INCLUDE_KV_EXTRACTION = (
    os.getenv("DOCLING_INCLUDE_KV_EXTRACTION", "False").lower() == "true"
)

# LaTeX/Formula formatting options
DOCLING_MATH_INLINE_DELIM = os.getenv("DOCLING_MATH_INLINE_DELIM", "auto")
DOCLING_MATH_BLOCK_DELIM = os.getenv("DOCLING_MATH_BLOCK_DELIM", "auto")

DOCLING_MATH_BLOCK_NEWLINE = parse_math_block_newline(
    os.getenv("DOCLING_MATH_BLOCK_NEWLINE", "auto")
)


def setup_logging():
    """Configures global logging for the library/CLI."""
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s"
    )
