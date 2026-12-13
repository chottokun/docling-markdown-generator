import json
import logging
import re
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor as ThreadPoolExecutor
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

import torch
from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
from docling.datamodel.backend_options import PdfBackendOptions
from docling.datamodel.base_models import ConversionStatus, InputFormat
from docling.datamodel.pipeline_options import (
    EasyOcrOptions,
    HeadingHierarchyOptions,
    OcrAutoOptions,
    PdfPipelineOptions,
    RapidOcrOptions,
    TableFormerMode,
    TableStructureOptions,
    TesseractOcrOptions,
)
from docling.document_converter import (
    DocumentConverter,
    EmailFormatOption,
    EpubFormatOption,
    ExcelFormatOption,
    HTMLFormatOption,
    ImageFormatOption,
    LatexFormatOption,
    MarkdownFormatOption,
    PdfFormatOption,
    PowerpointFormatOption,
    WordFormatOption,
    XBRLFormatOption,
)
from docling_core.transforms.serializer.markdown import (
    MarkdownParams,
)
from docling_core.types.doc import (
    DoclingDocument,
    ImageRefMode,
)

from .config import (
    DANGEROUS_SYSTEM_ROOTS,
    DO_CHART,
    DO_CODE,
    DO_FORMULA,
    DO_OCR,
    DOCLING_ALLOW_ABSOLUTE_OUTPUT_DIR,
    DOCLING_ARTIFACTS_PATH,
    DOCLING_CHAR_NORMALIZATION,
    DOCLING_CHUNK_MAX_TOKENS,
    DOCLING_CHUNK_TOKENIZER,
    DOCLING_CUDA_FLASH_ATTENTION,
    DOCLING_DOCUMENT_TIMEOUT,
    DOCLING_EMIT_CHUNKS,
    DOCLING_HEADING_HIERARCHY,
    DOCLING_INCLUDE_KV_EXTRACTION,
    DOCLING_INCLUDE_PAGE_BREAKS,
    DOCLING_MATH_BLOCK_DELIM,
    DOCLING_MATH_BLOCK_NEWLINE,
    DOCLING_MATH_INLINE_DELIM,
    DOCLING_NDLOCR_CHARACTER_INCLUSION,
    DOCLING_NDLOCR_ENDPOINT,
    DOCLING_NDLOCR_TIMEOUT,
    DOCLING_NUM_THREADS,
    DOCLING_OCR_ENGINE,
    DOCLING_OCR_LANG,
    DOCLING_PIPELINE,
    DOCLING_TABLE_CELL_MATCHING,
    DOCLING_TABLE_FORMAT,
    DOCLING_TABLE_MODE,
    DOCLING_VLM_API_KEY,
    DOCLING_VLM_ENABLED,
    DOCLING_VLM_ENDPOINT,
    DOCLING_VLM_MAX_CONCURRENT,
    DOCLING_VLM_MODEL,
    DOCLING_VLM_PROMPT,
    DOCLING_VLM_PROVIDER,
    IMAGE_DIR_NAME,
    IMAGE_RESOLUTION_SCALE,
    MD_OUTPUT_NAME,
    USE_GPU,
)
from .pool import (
    ThreadSafeModelPool as ThreadSafeModelPool,
)
from .pool import (
    _worker_initializer as _worker_initializer,
)
from .pool import (
    get_process_pool as get_process_pool,
)
from .pool import (
    process_pdf_multi_process_worker as process_pdf_multi_process_worker,
)
from .pool import (
    shutdown_process_pool as shutdown_process_pool,
)
from .serializers import (
    PAGE_BREAK_RE as PAGE_BREAK_RE,
)
from .serializers import (
    CustomMarkdownPictureSerializer as CustomMarkdownPictureSerializer,
)
from .serializers import (
    EnhancedMarkdownSerializer as EnhancedMarkdownSerializer,
)
from .serializers import (
    EnhancedMarkdownTextSerializer as EnhancedMarkdownTextSerializer,
)
from .serializers import (
    HTMLTableMarkdownSerializer as HTMLTableMarkdownSerializer,
)
from .utils import (
    extract_excel_images,
    generate_doc_slug,
    generate_image_filename,
    get_picture_page_no,
    sanitize_log_message,
)

# Configure logging
logger = logging.getLogger(__name__)


def is_cuda_compatible() -> bool:
    """
    Checks if CUDA is configured to be used, available, and compatible with PyTorch.
    Performs a brief real tensor operation on GPU to catch incompatible compute
    capability mismatches at startup.
    """
    if not USE_GPU:
        logger.info("GPU usage is disabled via configuration (USE_GPU=False).")
        return False

    try:
        if torch.cuda.is_available():
            device = torch.device("cuda")
            # Verify compute capability compatibility
            major, minor = torch.cuda.get_device_capability(device)
            capability = major + minor / 10.0
            # Modern PyTorch builds usually require CC >= 7.5. Older GPUs like GTX 1060 (sm_61)
            # are incompatible with current PyTorch installations and will cause errors/hangs during model runs.
            if capability < 7.5:
                logger.warning(
                    f"GPU compute capability {capability} (sm_{major}{minor}) is less than required 7.5. "
                    "Falling back to CPU."
                )
                return False

            # Run a dummy tensor operation to verify execution capability
            _x = torch.zeros(1, device=device)
            torch.cuda.synchronize()
            logger.info("CUDA is fully available and compatible with the current GPU.")
            return True
        logger.info("CUDA is not available on this system.")
        return False
    except Exception as e:
        logger.warning(
            f"CUDA is detected but not compatible with this PyTorch build. "
            f"Falling back to CPU. Details: {sanitize_log_message(e)}"
        )
        return False


def is_libreoffice_available() -> bool:
    """
    Checks if LibreOffice (soffice or libreoffice binary) is installed and available in PATH.
    LibreOffice is used for high-fidelity vector/EMF/WMF image conversions and chart rendering in Office documents.
    """
    return bool(shutil.which("libreoffice") or shutil.which("soffice"))


@dataclass
class DocumentConversionOptions:
    """Options for document conversion and serialization."""

    image_dir_name: str = IMAGE_DIR_NAME
    md_output_name: str = MD_OUTPUT_NAME
    image_scale: float = IMAGE_RESOLUTION_SCALE
    table_format: str = DOCLING_TABLE_FORMAT
    do_formula: bool = DO_FORMULA
    do_ocr: bool = DO_OCR
    do_chart: bool = DO_CHART  # New in docling v2.x
    do_code: bool = DO_CODE  # New in docling v2.x
    include_page_breaks: bool = (
        DOCLING_INCLUDE_PAGE_BREAKS  # New for RAG: inject page markers
    )
    include_kv_extraction: bool = (
        DOCLING_INCLUDE_KV_EXTRACTION  # New for RAG: extract KV pairs
    )
    vlm_enabled: bool = DOCLING_VLM_ENABLED
    vlm_provider: str = DOCLING_VLM_PROVIDER
    vlm_api_key: str = DOCLING_VLM_API_KEY
    vlm_model: str = DOCLING_VLM_MODEL
    vlm_endpoint: str = DOCLING_VLM_ENDPOINT
    vlm_prompt: str = DOCLING_VLM_PROMPT
    vlm_max_concurrent: int = DOCLING_VLM_MAX_CONCURRENT
    num_threads: int = DOCLING_NUM_THREADS
    document_timeout: float | None = DOCLING_DOCUMENT_TIMEOUT
    cuda_use_flash_attention: bool = DOCLING_CUDA_FLASH_ATTENTION
    heading_hierarchy: bool = DOCLING_HEADING_HIERARCHY
    char_normalization: bool = DOCLING_CHAR_NORMALIZATION
    ocr_engine: str = DOCLING_OCR_ENGINE
    ocr_lang: tuple[str, ...] = DOCLING_OCR_LANG
    ndlocr_endpoint: str = DOCLING_NDLOCR_ENDPOINT
    ndlocr_timeout: float = DOCLING_NDLOCR_TIMEOUT
    ndlocr_character_inclusion: bool = DOCLING_NDLOCR_CHARACTER_INCLUSION
    table_mode: str = DOCLING_TABLE_MODE
    table_cell_matching: bool = DOCLING_TABLE_CELL_MATCHING
    emit_chunks: bool = DOCLING_EMIT_CHUNKS
    chunk_max_tokens: int = DOCLING_CHUNK_MAX_TOKENS
    chunk_tokenizer: str = DOCLING_CHUNK_TOKENIZER
    pipeline: str = DOCLING_PIPELINE
    math_inline_delim: str = DOCLING_MATH_INLINE_DELIM
    math_block_delim: str = DOCLING_MATH_BLOCK_DELIM
    math_block_newline: Any = DOCLING_MATH_BLOCK_NEWLINE
    artifacts_path: Path | str | None = DOCLING_ARTIFACTS_PATH
    allow_absolute_output_dir: bool = DOCLING_ALLOW_ABSOLUTE_OUTPUT_DIR

    def to_dict(self) -> dict[str, Any]:
        """Converts options into a dictionary for serialization across process boundaries."""
        return {
            "image_dir_name": self.image_dir_name,
            "md_output_name": self.md_output_name,
            "image_scale": self.image_scale,
            "table_format": self.table_format,
            "do_formula": self.do_formula,
            "do_ocr": self.do_ocr,
            "do_chart": self.do_chart,
            "do_code": self.do_code,
            "include_page_breaks": self.include_page_breaks,
            "include_kv_extraction": self.include_kv_extraction,
            "vlm_enabled": self.vlm_enabled,
            "vlm_provider": self.vlm_provider,
            "vlm_api_key": self.vlm_api_key,
            "vlm_model": self.vlm_model,
            "vlm_endpoint": self.vlm_endpoint,
            "vlm_prompt": self.vlm_prompt,
            "vlm_max_concurrent": self.vlm_max_concurrent,
            "num_threads": self.num_threads,
            "document_timeout": self.document_timeout,
            "cuda_use_flash_attention": self.cuda_use_flash_attention,
            "heading_hierarchy": self.heading_hierarchy,
            "char_normalization": self.char_normalization,
            "ocr_engine": self.ocr_engine,
            "ocr_lang": list(self.ocr_lang),
            "ndlocr_endpoint": self.ndlocr_endpoint,
            "ndlocr_timeout": self.ndlocr_timeout,
            "ndlocr_character_inclusion": self.ndlocr_character_inclusion,
            "table_mode": self.table_mode,
            "table_cell_matching": self.table_cell_matching,
            "emit_chunks": self.emit_chunks,
            "chunk_max_tokens": self.chunk_max_tokens,
            "chunk_tokenizer": self.chunk_tokenizer,
            "pipeline": self.pipeline,
            "math_inline_delim": self.math_inline_delim,
            "math_block_delim": self.math_block_delim,
            "math_block_newline": self.math_block_newline,
            "artifacts_path": str(self.artifacts_path) if self.artifacts_path else None,
            "allow_absolute_output_dir": self.allow_absolute_output_dir,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DocumentConversionOptions":
        """Recreates options instance from a dictionary, handling Path conversions safely."""
        valid_keys = {f.name for f in fields(cls)}
        clean_data = {k: v for k, v in data.items() if k in valid_keys}
        raw_artifacts = clean_data.get("artifacts_path")
        if raw_artifacts:
            clean_data["artifacts_path"] = Path(raw_artifacts)
        else:
            clean_data["artifacts_path"] = None
        if "ocr_lang" in clean_data:
            raw_ocr_lang = clean_data["ocr_lang"]
            if isinstance(raw_ocr_lang, str):
                clean_data["ocr_lang"] = tuple(
                    x.strip() for x in raw_ocr_lang.split(",") if x.strip()
                )
            elif raw_ocr_lang is None:
                clean_data["ocr_lang"] = ()
            else:
                clean_data["ocr_lang"] = tuple(
                    str(x).strip() for x in raw_ocr_lang if str(x).strip()
                )
        return cls(**clean_data)


def _ensure_ndlocr_registered() -> None:
    """Dockerの--no-install-project環境でも動作するようNDLOCRプラグインを登録する。"""
    from docling.models.factories import get_ocr_factory

    from .ocr_ndlocr import NdlOcrModel

    factory = get_ocr_factory(allow_external_plugins=True)
    if "ndlocr" not in factory.registered_kind:
        factory.register(
            NdlOcrModel,
            plugin_name="ndlocr",
            plugin_module_name="docling_lib.ocr_ndlocr",
        )


def _build_ocr_options(options: DocumentConversionOptions):
    """設定値に応じて Docling の OCR オプションクラスを動的に生成する。"""
    from .ocr_ndlocr import NdlOcrOptions

    engine = (options.ocr_engine or "auto").strip().lower()
    langs = [lang.strip() for lang in (options.ocr_lang or ()) if lang.strip()]
    ocr_kwargs: dict[str, Any] = {"lang": langs} if langs else {}

    if engine == "ndlocr":
        ocr_kwargs.update(
            {
                "endpoint": options.ndlocr_endpoint,
                "timeout": options.ndlocr_timeout,
                "character_inclusion": options.ndlocr_character_inclusion,
            }
        )
        return NdlOcrOptions(**ocr_kwargs)

    engine_map = {
        "auto": OcrAutoOptions,
        "rapidocr": RapidOcrOptions,
        "easyocr": EasyOcrOptions,
        "tesseract": TesseractOcrOptions,
    }
    opt_cls = engine_map.get(engine)
    if opt_cls is None:
        logger.warning(
            f"Unknown OCR engine '{sanitize_log_message(engine)}', falling back to 'auto'."
        )
        opt_cls = OcrAutoOptions
    return opt_cls(**ocr_kwargs)


def _resolve_conversion_status(
    result: Any, input_path: Path
) -> tuple[bool, str | None]:
    """ConversionResult の status と errors を検査し、続行可否と Frontmatter 用ステータスを返す。"""
    status = getattr(result, "status", None)
    errors = getattr(result, "errors", [])
    if status == ConversionStatus.FAILURE:
        logger.error(
            f"Document conversion failed for {sanitize_log_message(input_path)}: {sanitize_log_message(errors)}"
        )
        return False, None
    if status == ConversionStatus.PARTIAL_SUCCESS:
        logger.warning(
            f"Document conversion partially succeeded for {sanitize_log_message(input_path)}: {sanitize_log_message(errors)}"
        )
        return True, "partial_success"
    return True, None


class PDFConverter:
    """
    A class to manage a reusable DocumentConverter instance for performance.
    """

    def __init__(
        self,
        options: DocumentConversionOptions | None = None,
    ):
        self.options = options or DocumentConversionOptions()
        pipeline_mode = (self.options.pipeline or "standard").strip().lower()
        if pipeline_mode == "vlm":
            pipeline_options: Any = self._configure_vlm_pipeline_options(self.options)
        else:
            pipeline_options = self._configure_pipeline_options(self.options)
        format_options = self._get_format_options(pipeline_options)
        self.doc_converter = DocumentConverter(format_options=format_options)

    def _configure_vlm_pipeline_options(
        self, options: DocumentConversionOptions
    ) -> Any:
        """VlmPipeline（GraniteDocling 等）用の VlmPipelineOptions を構築する。"""
        from docling.datamodel.pipeline_options import VlmPipelineOptions

        vlm_options = VlmPipelineOptions()
        if options.artifacts_path:
            vlm_options.artifacts_path = Path(options.artifacts_path)

        vlm_options.generate_picture_images = True
        vlm_options.images_scale = options.image_scale
        if options.document_timeout is not None and options.document_timeout > 0:
            vlm_options.document_timeout = options.document_timeout
        else:
            vlm_options.document_timeout = None

        acc_device = (
            AcceleratorDevice.AUTO if is_cuda_compatible() else AcceleratorDevice.CPU
        )
        vlm_options.accelerator_options = AcceleratorOptions(
            device=acc_device,
            num_threads=options.num_threads,
            cuda_use_flash_attention2=options.cuda_use_flash_attention,
        )
        return vlm_options

    def _configure_pipeline_options(
        self, options: DocumentConversionOptions
    ) -> PdfPipelineOptions:
        """Constructs and configures PdfPipelineOptions from DocumentConversionOptions."""
        pipeline_options = PdfPipelineOptions()
        if options.artifacts_path:
            pipeline_options.artifacts_path = Path(options.artifacts_path)

        pipeline_options.generate_picture_images = True
        pipeline_options.images_scale = options.image_scale
        pipeline_options.do_formula_enrichment = options.do_formula
        pipeline_options.do_ocr = options.do_ocr
        pipeline_options.do_chart_extraction = options.do_chart
        pipeline_options.do_code_enrichment = options.do_code
        if options.document_timeout is not None and options.document_timeout > 0:
            pipeline_options.document_timeout = options.document_timeout
        else:
            pipeline_options.document_timeout = None

        if options.include_page_breaks:
            pipeline_options.generate_page_images = True
            pipeline_options.generate_parsed_pages = True

        pipeline_options.heading_hierarchy_options = HeadingHierarchyOptions(
            enabled=options.heading_hierarchy
        )
        if (options.ocr_engine or "").strip().lower() == "ndlocr":
            _ensure_ndlocr_registered()
            pipeline_options.allow_external_plugins = True
        pipeline_options.ocr_options = _build_ocr_options(options)

        table_mode_str = (options.table_mode or "accurate").strip().lower()
        table_mode_enum = (
            TableFormerMode.FAST
            if table_mode_str == "fast"
            else TableFormerMode.ACCURATE
        )
        pipeline_options.table_structure_options = TableStructureOptions(
            mode=table_mode_enum,
            do_cell_matching=options.table_cell_matching,
        )

        acc_device = (
            AcceleratorDevice.AUTO if is_cuda_compatible() else AcceleratorDevice.CPU
        )
        pipeline_options.accelerator_options = AcceleratorOptions(
            device=acc_device,
            num_threads=options.num_threads,
            cuda_use_flash_attention2=options.cuda_use_flash_attention,
        )

        return pipeline_options

    def _get_format_options(
        self,
        pipeline_options: Any,
        options: DocumentConversionOptions | None = None,
    ) -> dict:
        """
        フォーマット別のパイプラインオプション辞書を構築する。
        PDF/Image のみに選択されたパイプラインオプションを適用し、他形式は Docling 標準のパイプラインを使用する。
        """
        actual_options = options or getattr(self, "options", None)
        pipeline_mode = (
            (actual_options.pipeline or "standard").strip().lower()
            if actual_options
            else "standard"
        )

        if pipeline_mode == "vlm":
            from docling.pipeline.vlm_pipeline import VlmPipeline

            pdf_opt = PdfFormatOption(
                pipeline_cls=VlmPipeline,
                pipeline_options=pipeline_options,
            )
            img_opt = ImageFormatOption(
                pipeline_cls=VlmPipeline,
                pipeline_options=pipeline_options,
            )
        else:
            do_char_norm = actual_options.char_normalization if actual_options else False
            pdf_backend_options = PdfBackendOptions(do_char_normalization=do_char_norm)
            pdf_opt = PdfFormatOption(
                pipeline_options=pipeline_options,
                backend_options=pdf_backend_options,
            )
            img_opt = ImageFormatOption(pipeline_options=pipeline_options)

        return {
            InputFormat.PDF: pdf_opt,
            InputFormat.IMAGE: img_opt,
            InputFormat.DOCX: WordFormatOption(),
            InputFormat.PPTX: PowerpointFormatOption(),
            InputFormat.XLSX: ExcelFormatOption(),
            InputFormat.HTML: HTMLFormatOption(),
            InputFormat.MD: MarkdownFormatOption(),
            InputFormat.EMAIL: EmailFormatOption(),
            InputFormat.EPUB: EpubFormatOption(),
            InputFormat.LATEX: LatexFormatOption(),
            InputFormat.XML_XBRL: XBRLFormatOption(),
        }

    def _hash_existing_pictures(self, doc: DoclingDocument) -> set[str]:
        """Computes SHA-256 hashes for existing picture items in doc.pictures."""
        import hashlib
        import io

        existing_hashes: set[str] = set()
        for existing_pic in doc.pictures:
            if (
                existing_pic.image
                and hasattr(existing_pic.image, "pil_image")
                and existing_pic.image.pil_image
            ):
                try:
                    buf = io.BytesIO()
                    existing_pic.image.pil_image.save(buf, format="PNG")
                    existing_hashes.add(hashlib.sha256(buf.getvalue()).hexdigest())
                except Exception:
                    pass
        return existing_hashes

    def _enrich_excel_pictures(self, doc: DoclingDocument, input_path: Path) -> None:
        """
        Inspects Excel (.xlsx) input files for embedded or pasted images in the ZIP archive
        that were not detected or extracted by the default openpyxl backend, and appends
        them to the DoclingDocument pictures list with correct page_no (sheet index) and cell position.
        """
        if not str(input_path).lower().endswith((".xlsx", ".xlsm")):
            return

        try:
            extracted_media = extract_excel_images(input_path)
            if not extracted_media:
                return

            from docling_core.types.doc import (
                BoundingBox,
                CoordOrigin,
                ImageRef,
                ProvenanceItem,
            )

            existing_hashes = self._hash_existing_pictures(doc)

            for item in extracted_media:
                pil_img = item.get("pil_image")
                sha256_hash = item.get("sha256", "")
                if pil_img is None:
                    continue

                if sha256_hash and sha256_hash in existing_hashes:
                    continue

                sheet_name = item.get("sheet_name", "Sheet1")
                sheet_idx = item.get("sheet_index", 1)
                row_idx = item.get("row", 0)
                col_idx = item.get("col", 0)

                image_ref = ImageRef.from_pil(image=pil_img, dpi=72)
                doc.add_picture(
                    image=image_ref,
                    prov=ProvenanceItem(
                        page_no=sheet_idx,
                        charspan=(0, 0),
                        bbox=BoundingBox.from_tuple(
                            (
                                float(col_idx),
                                float(row_idx),
                                float(col_idx) + float(pil_img.width),
                                float(row_idx) + float(pil_img.height),
                            ),
                            origin=CoordOrigin.TOPLEFT,
                        ),
                    ),
                )
                if sha256_hash:
                    existing_hashes.add(sha256_hash)

                logger.info(
                    f"Enriched Excel document with missing pasted image: {item.get('filename')} at {sheet_name}!R{row_idx}C{col_idx} (Page {sheet_idx})"
                )
        except Exception as e:
            logger.warning(
                f"Error enriching Excel pictures for {sanitize_log_message(input_path)}: {sanitize_log_message(e)}"
            )

    def convert(
        self,
        input_path: Path,
        output_dir: Path,
        options: DocumentConversionOptions | None = None,
    ) -> Path | None:
        """
        Converts the document to Markdown and extracts images.
        """
        # Use provided options or fall back to the instance's initialization options
        actual_options = options or self.options
        try:
            # Perform conversion
            result = self.doc_converter.convert(input_path)
            ok, conv_status = _resolve_conversion_status(result, input_path)
            if not ok:
                return None
            doc = result.document

            self._enrich_excel_pictures(doc, input_path)

            doc_slug = generate_doc_slug(input_path)
            return self._save_markdown(
                doc,
                output_dir,
                actual_options,
                slug=doc_slug,
                conversion_status=conv_status,
            )

        except (OSError, PermissionError) as e:
            # Propagate OSError and PermissionError as per instruction
            raise e
        except Exception as e:
            logger.error(
                f"Error converting document {sanitize_log_message(input_path)}: {sanitize_log_message(e)}"
            )
            return None

    def _validate_and_resolve_paths(
        self, output_dir: Path, image_dir_name: str, md_output_name: str
    ) -> tuple[Path, Path]:
        """
        Validates output paths for security and resolves them.
        """
        try:
            resolved_output_dir = output_dir.resolve()
            resolved_images_dir = (output_dir / image_dir_name).resolve()
            resolved_md_path = (output_dir / md_output_name).resolve()

            if not resolved_images_dir.is_relative_to(resolved_output_dir):
                logger.error(
                    "Security Error: Traversal detected in image directory %s",
                    sanitize_log_message(image_dir_name),
                )
                raise ValueError("Traversal detected in image directory")

            if not resolved_md_path.is_relative_to(resolved_output_dir):
                logger.error(
                    "Security Error: Traversal detected in markdown output name %s",
                    sanitize_log_message(md_output_name),
                )
                raise ValueError("Traversal detected in markdown output name")

            return resolved_images_dir, resolved_md_path

        except Exception as e:
            logger.error(
                f"Security Error during path resolution: {sanitize_log_message(e)}"
            )
            raise

    def _prefetch_vlm_captions(
        self, doc: DoclingDocument, actual_options: DocumentConversionOptions
    ) -> dict[str, str]:
        """
        Prefetch VLM captions for all pictures in the document in parallel using ThreadPoolExecutor.
        """
        vlm_captions: dict[str, str] = {}
        if not actual_options.vlm_enabled or not doc.pictures:
            return vlm_captions

        from concurrent.futures import ThreadPoolExecutor

        from .vlm import generate_caption_sync

        def fetch_task(item):
            if item.image and item.image.pil_image:
                try:
                    caption = generate_caption_sync(
                        image=item.image.pil_image,
                        provider=actual_options.vlm_provider,
                        api_key=actual_options.vlm_api_key,
                        model=actual_options.vlm_model,
                        endpoint=actual_options.vlm_endpoint,
                        prompt=actual_options.vlm_prompt,
                        vlm_max_concurrent=actual_options.vlm_max_concurrent,
                    )
                    return item.self_ref, caption
                except Exception as e:
                    logger.warning(
                        f"Failed to prefetch VLM caption for {item.self_ref}: "
                        f"{sanitize_log_message(e)}"
                    )
            return item.self_ref, ""

        def is_valid_image(item) -> bool:
            if not item.image:
                return False
            try:
                return item.image.pil_image is not None
            except Exception as e:
                logger.warning(
                    f"Skipping VLM prefetch for {item.self_ref} because image could not be loaded: "
                    f"{sanitize_log_message(e)}"
                )
                return False

        # We filter out items without valid images to avoid submitting empty tasks
        valid_items = [item for item in doc.pictures if is_valid_image(item)]
        if not valid_items:
            return vlm_captions

        if len(valid_items) == 1:
            # Sequential execution for single-image documents to avoid threadpool overhead
            self_ref, caption = fetch_task(valid_items[0])
            if caption:
                vlm_captions[self_ref] = caption
        else:
            # Parallel execution, bounded by vlm_max_concurrent and capped at 32
            max_workers = min(len(valid_items), actual_options.vlm_max_concurrent, 32)
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                results = executor.map(fetch_task, valid_items)
                for self_ref, caption in results:
                    if caption:
                        vlm_captions[self_ref] = caption

        return vlm_captions

    def _apply_vlm_captions_to_document(
        self,
        doc: DoclingDocument,
        vlm_captions: dict[str, str],
        options: DocumentConversionOptions,
    ) -> None:
        """取得した VLM キャプションを DoclingDocument の PictureItem.meta.description へ書き戻す。"""
        if not vlm_captions or not getattr(doc, "pictures", None):
            return

        from docling_core.types.doc import DescriptionMetaField, PictureMeta

        created_by = f"{options.vlm_provider}:{options.vlm_model}"
        for pic in doc.pictures:
            caption = vlm_captions.get(getattr(pic, "self_ref", ""))
            if not caption:
                continue
            desc_field = DescriptionMetaField(text=caption, created_by=created_by)
            if getattr(pic, "meta", None) is not None:
                pic.meta.description = desc_field
            else:
                pic.meta = PictureMeta(description=desc_field)

    def _serialize_to_markdown(
        self,
        doc: DoclingDocument,
        table_format: str,
        options: DocumentConversionOptions | None = None,
        image_tag_template: str | None = None,
        slug: str | None = None,
    ) -> str:
        """
        Serializes the document to Markdown using the enhanced serializer.
        """
        actual_options = options or self.options

        # 1. Prefetch VLM captions in parallel and sync back to PictureItem.meta
        vlm_captions = self._prefetch_vlm_captions(doc, actual_options)
        self._apply_vlm_captions_to_document(doc, vlm_captions, actual_options)

        # 2. Configure enhanced custom serializer
        serializer = EnhancedMarkdownSerializer(
            doc=doc,
            table_format=table_format,
            vlm_enabled=actual_options.vlm_enabled,
            vlm_provider=actual_options.vlm_provider,
            vlm_api_key=actual_options.vlm_api_key,
            vlm_model=actual_options.vlm_model,
            vlm_endpoint=actual_options.vlm_endpoint,
            vlm_prompt=actual_options.vlm_prompt,
            vlm_max_concurrent=actual_options.vlm_max_concurrent,
            vlm_captions=vlm_captions,
            image_dir_name=actual_options.image_dir_name,
            image_tag_template=image_tag_template,
            slug=slug,
            math_inline_delim=actual_options.math_inline_delim,
            math_block_delim=actual_options.math_block_delim,
            math_block_newline=actual_options.math_block_newline,
            params=MarkdownParams(
                image_mode=ImageRefMode.REFERENCED,
                image_placeholder="<!-- image -->",
                page_break_placeholder="<!-- PAGE_BREAK_MARKER -->"
                if actual_options.include_page_breaks
                else None,
            ),
        )

        # Serialize
        ser_res = serializer.serialize()
        return ser_res.text

    def _apply_metadata_frontmatter(
        self,
        doc: DoclingDocument,
        md_content: str,
        options: DocumentConversionOptions | None = None,
        conversion_status: str | None = None,
    ) -> str:
        """
        Adds metadata as YAML frontmatter to the Markdown content if available.
        """
        actual_options = options or self.options
        metadata: dict[str, Any] = {}
        if doc.name:
            # Sanitize doc.name to prevent YAML frontmatter injection
            metadata["title"] = doc.name.replace("\n", " ").replace("\r", " ")

        # Add more RAG-specific metadata
        if hasattr(doc, "num_pages") and callable(doc.num_pages):
            try:
                page_count = doc.num_pages()
                if page_count > 0:
                    metadata["page_count"] = page_count
            except Exception as e:
                logger.warning(
                    f"Failed to extract page count: {sanitize_log_message(e)}"
                )

        if conversion_status:
            metadata["conversion_status"] = conversion_status

        if metadata:
            import yaml  # type: ignore[import-untyped]

            # default_flow_style=False ensures it doesn't use {key: value} block style
            # which might have caused some assertion issues with quoting
            yaml_frontmatter = yaml.dump(
                metadata, allow_unicode=True, default_flow_style=False
            ).strip()
            md_content = f"---\n{yaml_frontmatter}\n---\n\n{md_content}"

        # プレースホルダ文字列のダミー出力は廃止。将来的な実抽出導入までは警告ログのみ記録する
        if actual_options.include_kv_extraction:
            logger.warning(
                "include_kv_extraction is enabled, but placeholder output has been removed; skipping dummy Key Information section."
            )

        return md_content

    def _prepare_output_directories(self, output_dir: Path, images_dir: Path) -> None:
        """
        Ensures that the output and images directories exist and have permissive permissions
        so that host-mounted users can seamlessly manage generated files.
        """
        output_dir.mkdir(parents=True, exist_ok=True)
        images_dir.mkdir(parents=True, exist_ok=True)
        try:
            output_dir.chmod(0o777)
            images_dir.chmod(0o777)
        except Exception:
            pass

    def _write_markdown_file(self, md_path: Path, content: str) -> None:
        """
        Writes the Markdown content to the specified path and ensures proper permissions.
        """
        md_path.write_text(content, encoding="utf-8")
        try:
            md_path.chmod(0o666)
        except Exception:
            pass

    def _save_markdown(
        self,
        doc: DoclingDocument,
        output_dir: Path,
        options: DocumentConversionOptions | None = None,
        slug: str | None = None,
        conversion_status: str | None = None,
    ) -> Path:
        """
        Helper method to save the document as Markdown and images.
        Uses an enhanced custom serializer based on the provided or instance configuration.
        """
        actual_options = options or self.options
        image_dir_name = actual_options.image_dir_name
        md_output_name = actual_options.md_output_name

        # 1. Path Resolution and Security Checks
        resolved_images_dir, resolved_md_path = self._validate_and_resolve_paths(
            output_dir=output_dir,
            image_dir_name=image_dir_name,
            md_output_name=md_output_name,
        )

        # 2. Create directories
        self._prepare_output_directories(output_dir, resolved_images_dir)

        # 3. Serialization
        effective_slug = (
            slug
            or (generate_doc_slug(doc.name) if getattr(doc, "name", None) else "document")
        )
        md_content = self._serialize_to_markdown(
            doc=doc,
            table_format=actual_options.table_format,
            options=actual_options,
            slug=effective_slug,
        )

        # 4. Post-processing (RAG optimizations)
        if actual_options.include_page_breaks:
            # Prepend the page break marker for Page 1 if it is not already present
            if not md_content.strip().startswith("<!-- PAGE_BREAK: Page 1 -->"):
                md_content = "<!-- PAGE_BREAK: Page 1 -->\n\n" + md_content

        # 5. Metadata / Frontmatter
        md_content = self._apply_metadata_frontmatter(
            doc=doc,
            md_content=md_content,
            options=actual_options,
            conversion_status=conversion_status,
        )

        # 6. Save images
        self._save_images(doc, resolved_images_dir, slug=effective_slug)

        # 7. Save output
        self._write_markdown_file(resolved_md_path, md_content)

        # 8. Emit structured RAG chunks if requested
        if actual_options.emit_chunks:
            self._save_chunks(doc, output_dir, actual_options)

        return output_dir / md_output_name

    def _save_chunks(
        self,
        doc: DoclingDocument,
        output_dir: Path,
        options: DocumentConversionOptions,
    ) -> Path | None:
        """HybridChunker（オフライン時等は HierarchicalChunker へフォールバック）でチャンク化し chunks.jsonl に保存する。"""
        from docling_core.transforms.chunker.hierarchical_chunker import (
            HierarchicalChunker,
        )
        from docling_core.transforms.chunker.hybrid_chunker import HybridChunker

        chunk_tokenizer = (options.chunk_tokenizer or "").strip()
        chunk_max_tokens = options.chunk_max_tokens
        artifacts_path = str(options.artifacts_path).strip() if options.artifacts_path else ""

        try:
            active_chunker: Any
            if (
                chunk_tokenizer
                or (
                    chunk_max_tokens
                    and chunk_max_tokens > 0
                    and chunk_max_tokens != 512
                )
                or artifacts_path
            ):
                model_name = chunk_tokenizer or "sentence-transformers/all-MiniLM-L6-v2"
                from docling_core.transforms.chunker.tokenizer.huggingface import (
                    HuggingFaceTokenizer,
                )

                max_tokens = (
                    chunk_max_tokens
                    if (chunk_max_tokens and chunk_max_tokens > 0)
                    else None
                )
                hf_kwargs: dict[str, Any] = {
                    "model_name": model_name,
                    "max_tokens": max_tokens,
                }
                if artifacts_path:
                    hf_kwargs["artifacts_path"] = artifacts_path

                tokenizer = HuggingFaceTokenizer.from_pretrained(**hf_kwargs)
                active_chunker = HybridChunker(tokenizer=tokenizer)
            else:
                active_chunker = HybridChunker()
            chunks = list(active_chunker.chunk(dl_doc=doc))
        except Exception as e:
            logger.warning(
                f"HybridChunker unavailable; falling back to HierarchicalChunker: "
                f"{sanitize_log_message(e)}"
            )
            active_chunker = HierarchicalChunker()
            chunks = list(active_chunker.chunk(dl_doc=doc))

        resolved_output_dir = output_dir.resolve()
        chunks_path = (output_dir / "chunks.jsonl").resolve()
        if not chunks_path.is_relative_to(resolved_output_dir):
            raise ValueError("Traversal detected in chunks output path")

        with chunks_path.open("w", encoding="utf-8") as f:
            for idx, chunk in enumerate(chunks):
                headings = list(getattr(chunk.meta, "headings", None) or [])
                doc_items = getattr(chunk.meta, "doc_items", None) or []
                pages = sorted(
                    {
                        prov.page_no
                        for item in doc_items
                        for prov in (getattr(item, "prov", None) or [])
                        if getattr(prov, "page_no", None) is not None
                    }
                )
                record = {
                    "chunk_index": idx,
                    "text": chunk.text,
                    "contextualized_text": active_chunker.contextualize(chunk=chunk),
                    "headings": headings,
                    "pages": pages,
                }
                f.write(json.dumps(record, ensure_ascii=False) + "\n")

        try:
            chunks_path.chmod(0o666)
        except Exception:
            pass

        return chunks_path

    def _process_and_save_single_image(
        self,
        i: int,
        element: Any,
        images_dir: Path,
        doc_slug: str,
    ) -> None:
        """Saves a single extracted picture to disk using the standard naming scheme."""
        page_no = get_picture_page_no(element)
        image_filename = generate_image_filename(doc_slug, page_no, i + 1)
        image_path = images_dir / image_filename
        try:
            element.image.pil_image.save(image_path)
            try:
                image_path.chmod(0o666)
            except Exception:
                pass
            logger.debug(f"Saved image: {image_path}")
        except Exception as e:
            logger.warning(
                f"Failed to save image {image_path}: {sanitize_log_message(e)}"
            )

    def _save_images(
        self, doc: DoclingDocument, images_dir: Path, slug: str | None = None
    ) -> None:
        """
        Saves images extracted from the document to the specified directory.
        Follows the naming pattern: {doc_slug}_p{page}_{index}.png
        """
        valid_pictures = [
            (i, element)
            for i, element in enumerate(doc.pictures)
            if element.image and element.image.pil_image
        ]

        if not valid_pictures:
            return

        doc_slug = slug or (generate_doc_slug(doc.name) if getattr(doc, "name", None) else "document")

        if len(valid_pictures) == 1:
            # Sequential execution for single-image documents to avoid threadpool overhead
            i, element = valid_pictures[0]
            self._process_and_save_single_image(i, element, images_dir, doc_slug)
        else:
            # Parallel execution for multi-image files, dynamically bounding workers
            max_workers = min(len(valid_pictures), 32)
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                for i, element in valid_pictures:
                    executor.submit(
                        self._process_and_save_single_image,
                        i,
                        element,
                        images_dir,
                        doc_slug,
                    )


class EnhancedDoclingConverter:
    """
    Enhanced Docling Converter wrapper that produces customized image tags
    using custom templates (e.g. `![[assets/{slug}/{image_name}]]`)
    and allows extracting/saving images directly to a specified directory.
    """

    def __init__(self, docling_converter: PDFConverter | None = None):
        self.docling_converter = docling_converter or PDFConverter()

    def convert_to_markdown(
        self,
        input_path: Path,
        slug: str | None = None,
        image_tag_template: str = "![{image_name}](assets/{slug}/{image_name})",
        assets_dir: Path | None = None,
    ) -> str:
        """
        Converts document at input_path and returns the markdown text with formatted image tags.
        If assets_dir is provided, saves images in that directory.
        """
        input_path = Path(input_path)
        # 1. Convert input document using docling_converter
        result = self.docling_converter.doc_converter.convert(input_path)
        ok, conv_status = _resolve_conversion_status(result, input_path)
        if not ok:
            raise RuntimeError(f"Document conversion failed for {input_path}")
        doc = result.document
        self.docling_converter._enrich_excel_pictures(doc, input_path)

        # 2. Determine slug: prioritize explicit slug, then assets_dir.name, then generated slug from filename
        if slug is None:
            if assets_dir is not None:
                slug = assets_dir.name
            else:
                raw_slug = input_path.stem.lower()
                # Replace non-alphanumeric characters with hyphens
                slug = re.sub(r"[^a-z0-9]+", "-", raw_slug).strip("-")
                if not slug:
                    slug = "document"

        # 3. Save images to assets_dir if provided
        if assets_dir is not None:
            assets_dir = Path(assets_dir)
            assets_dir.mkdir(parents=True, exist_ok=True)
            self.docling_converter._save_images(doc, assets_dir, slug=slug)

        # 4. Render the document with custom image tags
        return self._render_with_image_tags(
            doc,
            template=image_tag_template,
            slug=slug,
            conversion_status=conv_status,
        )

    def _render_with_image_tags(
        self,
        doc: DoclingDocument,
        template: str,
        slug: str,
        conversion_status: str | None = None,
    ) -> str:
        """
        Renders the document's structure to Markdown text using CustomMarkdownPictureSerializer
        with custom template and slug.
        """
        # We invoke the internal _serialize_to_markdown of docling_converter
        md_content = self.docling_converter._serialize_to_markdown(
            doc=doc,
            table_format=self.docling_converter.options.table_format,
            options=self.docling_converter.options,
            image_tag_template=template,
            slug=slug,
        )

        # Post-process page breaks if required by options
        if self.docling_converter.options.include_page_breaks:
            if not md_content.strip().startswith("<!-- PAGE_BREAK: Page 1 -->"):
                md_content = "<!-- PAGE_BREAK: Page 1 -->\n\n" + md_content

        # Apply metadata frontmatter if available
        md_content = self.docling_converter._apply_metadata_frontmatter(
            doc=doc,
            md_content=md_content,
            options=self.docling_converter.options,
            conversion_status=conversion_status,
        )

        return md_content


# Thread-safe model pool for reuse
_model_pool = ThreadSafeModelPool(max_size=4)
_converter_lock = threading.Lock()
_default_pdf_converter: PDFConverter | None = None


def _validate_input_path(pdf_path: Path) -> bool:
    """Checks if the input file exists and logs an error if not."""
    if not pdf_path.exists():
        logger.error(f"Input file not found: {pdf_path}")
        return False
    return True


def _validate_output_security(
    output_dir: Path, allow_absolute: bool | None = None
) -> bool:
    """
    Implements the output directory security check to prevent path traversal
    and unwanted system directory overwrites. Supports absolute paths if enabled.
    """
    if allow_absolute is None:
        allow_absolute = DOCLING_ALLOW_ABSOLUTE_OUTPUT_DIR

    # Block path traversal sequences like '..' immediately
    if ".." in output_dir.parts:
        logger.error(
            "Security Error: Traversal sequence '..' detected in output directory: "
            f"{sanitize_log_message(output_dir)}"
        )
        return False

    try:
        cwd = Path.cwd().resolve()

        resolved_out = output_dir.resolve()

        # Check if resolved_out is CWD or inside CWD (always safe)
        if resolved_out.is_relative_to(cwd):
            return True

        if output_dir.is_absolute() or resolved_out.is_absolute():
            if not allow_absolute:
                logger.error(
                    "Security Error: Absolute output directory is disabled and outside CWD: "
                    f"{sanitize_log_message(output_dir)}"
                )
                return False

            # Block dangerous system directories and their subpaths / exact root matches
            for root in DANGEROUS_SYSTEM_ROOTS:
                if root in (Path("/"), Path("C:\\"), Path("C:/")):
                    if resolved_out == root:
                        logger.error(
                            "Security Error: Output directory targets system root directory: "
                            f"{sanitize_log_message(output_dir)}"
                        )
                        return False
                else:
                    if resolved_out == root or resolved_out.is_relative_to(root):
                        logger.error(
                            "Security Error: Output directory targets a dangerous system root: "
                            f"{sanitize_log_message(output_dir)}"
                        )
                        return False

            return True

        else:
            resolved_out = (cwd / output_dir).resolve()
            if not resolved_out.is_relative_to(cwd):
                logger.error(
                    "Security Error: Traversal detected in output directory "
                    f"{sanitize_log_message(output_dir)}"
                )
                return False
            return True

    except Exception as e:
        logger.error(
            f"Security Error during path resolution: {sanitize_log_message(e)}"
        )
        return False


def _get_or_create_converter(
    options: DocumentConversionOptions,
) -> PDFConverter:
    """
    Manages and retrieves a cached PDFConverter instance from the model pool.
    """
    global _default_pdf_converter
    if _default_pdf_converter is None:
        _model_pool._pool.clear()
        _model_pool._access_order.clear()

    _default_pdf_converter = _model_pool.get_converter(options)
    return _default_pdf_converter


def process_pdf(
    pdf_path: Path,
    output_dir: Path,
    options: DocumentConversionOptions | None = None,
    converter: DocumentConverter | None = None,
) -> Path | None:
    """
    High-level function to process a document (PDF, DOCX, etc.).

    Args:
        pdf_path: Path to the input document.
        output_dir: Directory where the output will be saved.
        options: Optional DocumentConversionOptions to customize the conversion.
        converter: Optional explicit docling DocumentConverter instance to use.

    Returns:
        Path to the generated Markdown file, or None if processing failed.
    """
    # 1. Input Validation
    if not _validate_input_path(pdf_path):
        return None

    # 2. Security Check: Path Traversal
    actual_options = options or DocumentConversionOptions()
    if not _validate_output_security(
        output_dir, allow_absolute=actual_options.allow_absolute_output_dir
    ):
        return None

    # 3. Processing
    try:
        actual_options = options or DocumentConversionOptions()
        with _converter_lock:
            # 共有コンバータの取得・キャッシュ登録のみロックで保護し、変換実行時の直列化を防ぐ
            shared_converter = _get_or_create_converter(actual_options)

        if converter:
            # Use explicit converter (already configured) but still use our
            # saving logic
            result = converter.convert(pdf_path)
            ok, conv_status = _resolve_conversion_status(result, pdf_path)
            if not ok:
                return None
            doc = result.document
            doc_slug = generate_doc_slug(pdf_path)
            return shared_converter._save_markdown(
                doc,
                output_dir,
                actual_options,
                slug=doc_slug,
                conversion_status=conv_status,
            )

        return shared_converter.convert(pdf_path, output_dir, actual_options)

    except (OSError, PermissionError) as e:
        logger.error(f"Could not create output directory: {sanitize_log_message(e)}")
        return None
    except Exception as e:
        logger.error(f"Workflow Error: {sanitize_log_message(e)}")
        return None


__all__ = [
    "PDFConverter",
    "DocumentConversionOptions",
    "process_pdf",
    "EnhancedDoclingConverter",
    "CustomMarkdownPictureSerializer",
    "EnhancedMarkdownTextSerializer",
    "HTMLTableMarkdownSerializer",
    "EnhancedMarkdownSerializer",
    "ThreadSafeModelPool",
    "_worker_initializer",
    "process_pdf_multi_process_worker",
    "get_process_pool",
    "shutdown_process_pool",
    "PAGE_BREAK_RE",
    "is_cuda_compatible",
    "is_libreoffice_available",
]
