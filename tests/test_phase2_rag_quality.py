"""Phase 2（RAG品質向上・設定拡充・HybridChunker・KV整理）の検証テスト。"""

import json
import logging
from unittest.mock import MagicMock, patch

from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import (
    EasyOcrOptions,
    OcrAutoOptions,
    RapidOcrOptions,
    TableFormerMode,
    TesseractOcrOptions,
)
from docling_core.types.doc import DoclingDocument
from docling_core.types.doc.document import BoundingBox, CoordOrigin, ProvenanceItem

from src.docling_lib import cli, converter, server


def test_heading_hierarchy_and_table_structure_options():
    """HeadingHierarchyOptions と TableStructureOptions が設定通り構築されることを検証する。"""
    pdf_conv = converter.PDFConverter.__new__(converter.PDFConverter)

    opts_default = converter.DocumentConversionOptions()
    pipeline_default = pdf_conv._configure_pipeline_options(opts_default)
    assert pipeline_default.heading_hierarchy_options.enabled is True
    assert pipeline_default.table_structure_options.mode == TableFormerMode.ACCURATE
    assert pipeline_default.table_structure_options.do_cell_matching is True

    opts_custom = converter.DocumentConversionOptions(
        heading_hierarchy=False,
        table_mode="fast",
        table_cell_matching=False,
    )
    pipeline_custom = pdf_conv._configure_pipeline_options(opts_custom)
    assert pipeline_custom.heading_hierarchy_options.enabled is False
    assert pipeline_custom.table_structure_options.mode == TableFormerMode.FAST
    assert pipeline_custom.table_structure_options.do_cell_matching is False


def test_char_normalization_backend_options():
    """PdfBackendOptions の do_char_normalization がデフォルト False で、設定により切り替わることを検証する。"""
    pdf_conv = converter.PDFConverter.__new__(converter.PDFConverter)
    pdf_opts = pdf_conv._configure_pipeline_options(
        converter.DocumentConversionOptions(char_normalization=False)
    )
    fmt_default = pdf_conv._get_format_options(
        pdf_opts, converter.DocumentConversionOptions(char_normalization=False)
    )
    assert fmt_default[InputFormat.PDF].backend_options.do_char_normalization is False

    fmt_enabled = pdf_conv._get_format_options(
        pdf_opts, converter.DocumentConversionOptions(char_normalization=True)
    )
    assert fmt_enabled[InputFormat.PDF].backend_options.do_char_normalization is True


def test_ocr_engine_and_lang_selection(caplog):
    """OCR エンジンと OCR 言語が動的に選択・生成されることを検証する。"""
    assert isinstance(
        converter._build_ocr_options(
            converter.DocumentConversionOptions(ocr_engine="auto", ocr_lang=())
        ),
        OcrAutoOptions,
    )

    rapid = converter._build_ocr_options(
        converter.DocumentConversionOptions(
            ocr_engine="rapidocr", ocr_lang=("ja", "en")
        )
    )
    assert isinstance(rapid, RapidOcrOptions)
    assert rapid.lang == ["ja", "en"]

    easy = converter._build_ocr_options(
        converter.DocumentConversionOptions(ocr_engine="easyocr", ocr_lang=("ja",))
    )
    assert isinstance(easy, EasyOcrOptions)
    assert easy.lang == ["ja"]

    tess = converter._build_ocr_options(
        converter.DocumentConversionOptions(ocr_engine="tesseract", ocr_lang=("jpn",))
    )
    assert isinstance(tess, TesseractOcrOptions)
    assert tess.lang == ["jpn"]

    with caplog.at_level(logging.WARNING):
        fallback = converter._build_ocr_options(
            converter.DocumentConversionOptions(ocr_engine="invalid_engine")
        )
    assert isinstance(fallback, OcrAutoOptions)
    assert "Unknown OCR engine" in caplog.text


def test_model_pool_cache_key_separates_phase2_options(monkeypatch):
    """ThreadSafeModelPool が Phase 2 の主要パイプラインオプションごとにキャッシュを分離することを検証する。"""
    created_keys: list[tuple] = []

    class DummyPDFConverter:
        def __init__(self, options):
            created_keys.append((options.ocr_engine, options.table_mode, options.heading_hierarchy))
            self.options = options

    monkeypatch.setattr(converter, "PDFConverter", DummyPDFConverter)
    pool = converter.ThreadSafeModelPool(max_size=4)

    opt_a = converter.DocumentConversionOptions(ocr_engine="auto", table_mode="accurate")
    opt_b = converter.DocumentConversionOptions(ocr_engine="rapidocr", table_mode="accurate")
    opt_c = converter.DocumentConversionOptions(ocr_engine="rapidocr", table_mode="fast")

    conv_a1 = pool.get_converter(opt_a)
    conv_a2 = pool.get_converter(opt_a)
    conv_b = pool.get_converter(opt_b)
    conv_c = pool.get_converter(opt_c)

    assert conv_a1 is conv_a2
    assert conv_a1 is not conv_b
    assert conv_b is not conv_c
    assert len(created_keys) == 3


def test_japanese_headings_and_dash_minus_preservation_and_chunks(tmp_path):
    """日本語見出し階層（H1/H2/H3）・日本語記号（――, −）保持と chunks.jsonl 出力を検証する。"""
    doc = DoclingDocument(name="japanese_report")
    prov_p1 = ProvenanceItem(
        page_no=1,
        charspan=(0, 10),
        bbox=BoundingBox(l=0, t=0, r=100, b=20, coord_origin=CoordOrigin.TOPLEFT),
    )
    doc.add_heading(text="第1章 概要", level=1, prov=prov_p1)
    doc.add_heading(text="1.1 調査対象", level=2, prov=prov_p1)
    doc.add_heading(text="1.1.1 数値指標", level=3, prov=prov_p1)
    doc.add_text(
        label="text",
        text="気温差は−5.2℃であり、範囲は10――20℃である。",
        prov=prov_p1,
    )

    pdf_conv = converter.PDFConverter.__new__(converter.PDFConverter)
    pdf_conv.options = converter.DocumentConversionOptions(
        emit_chunks=True,
        allow_absolute_output_dir=True,
    )
    pdf_conv.doc_converter = MagicMock()

    out_md = pdf_conv._save_markdown(doc, tmp_path, pdf_conv.options, slug="jp-report")
    assert out_md.exists()
    md_text = out_md.read_text(encoding="utf-8")

    # 見出し階層と日本語特殊文字（U+2015, U+2212）が保持されていること
    assert "# 第1章 概要" in md_text
    assert "## 1.1 調査対象" in md_text
    assert "### 1.1.1 数値指標" in md_text
    assert "−5.2℃" in md_text
    assert "10――20℃" in md_text

    # chunks.jsonl が生成され、見出しとページ番号メタデータを含むこと
    chunks_file = tmp_path / "chunks.jsonl"
    assert chunks_file.exists()
    lines = [
        json.loads(line)
        for line in chunks_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(lines) >= 1
    first_chunk = lines[0]
    assert "contextualized_text" in first_chunk
    assert "第1章 概要" in first_chunk["headings"]
    assert 1 in first_chunk["pages"]
    assert "−5.2℃" in first_chunk["text"]
    assert "10――20℃" in first_chunk["text"]


def test_include_kv_extraction_does_not_emit_placeholder(caplog):
    """include_kv_extraction=True でもプレースホルダ文字列を出力しないことを検証する。"""
    pdf_conv = converter.PDFConverter.__new__(converter.PDFConverter)
    opts = converter.DocumentConversionOptions(include_kv_extraction=True)
    pdf_conv.options = opts

    doc = DoclingDocument(name="kv_doc")
    with caplog.at_level(logging.WARNING):
        result = pdf_conv._apply_metadata_frontmatter(doc, "# Body", opts)

    assert "Placeholder (Requires VLM/LLM)" not in result
    assert "## Key Information" not in result
    assert "placeholder output has been removed" in caplog.text


def test_phase2_cli_and_server_options():
    """CLI パーサおよび FastAPI 変換リクエストが Phase 2 オプションを受け取れることを検証する。"""
    parser = cli.setup_parser()
    parsed = parser.parse_args(
        [
            "input.pdf",
            "--no-heading-hierarchy",
            "--char-normalization",
            "--ocr-engine",
            "rapidocr",
            "--ocr-lang",
            "ja,en",
            "--table-mode",
            "fast",
            "--no-table-cell-matching",
            "--emit-chunks",
            "--chunk-max-tokens",
            "256",
            "--chunk-tokenizer",
            "custom/tokenizer",
        ]
    )
    assert parsed.heading_hierarchy is False
    assert parsed.char_normalization is True
    assert parsed.ocr_engine == "rapidocr"
    assert parsed.ocr_lang == "ja,en"
    assert parsed.table_mode == "fast"
    assert parsed.table_cell_matching is False
    assert parsed.emit_chunks is True
    assert parsed.chunk_max_tokens == 256
    assert parsed.chunk_tokenizer == "custom/tokenizer"

    req = server.DocumentConversionRequest(
        table_format="html",
        include_page_breaks=False,
        include_kv_extraction=False,
        vlm_enabled=False,
        vlm_provider="ollama",
        vlm_api_key="",
        vlm_model="qwen2-vl:2b",
        vlm_endpoint="http://localhost:11434",
        vlm_prompt="desc",
        vlm_max_concurrent=5,
        num_threads=4,
        cuda_use_flash_attention=False,
        math_inline_delim="auto",
        math_block_delim="auto",
        math_block_newline="auto",
        heading_hierarchy=False,
        char_normalization=True,
        ocr_engine="tesseract",
        ocr_lang="jpn,eng",
        table_mode="fast",
        table_cell_matching=False,
        emit_chunks=True,
        chunk_max_tokens=256,
        chunk_tokenizer="custom/tokenizer",
    )
    opts = server._build_conversion_options(req)
    assert opts.heading_hierarchy is False
    assert opts.char_normalization is True
    assert opts.ocr_engine == "tesseract"
    assert opts.ocr_lang == ("jpn", "eng")
    assert opts.table_mode == "fast"
    assert opts.table_cell_matching is False
    assert opts.emit_chunks is True
    assert opts.chunk_max_tokens == 256
    assert opts.chunk_tokenizer == "custom/tokenizer"


def test_chunks_offline_fallback_to_hierarchical_chunker(tmp_path, caplog):
    """HybridChunker がオフライン等で OSError を起こした場合に HierarchicalChunker へフォールバックすることを検証する。"""
    doc = DoclingDocument(name="offline_doc")
    doc.add_heading(text="オフライン章", level=1)
    doc.add_text(label="text", text="オフライン環境でもチャンク生成を継続する。")

    pdf_conv = converter.PDFConverter.__new__(converter.PDFConverter)
    opts = converter.DocumentConversionOptions(
        emit_chunks=True,
        allow_absolute_output_dir=True,
    )

    with patch(
        "docling_core.transforms.chunker.hybrid_chunker.HybridChunker",
        side_effect=OSError("offline hub error"),
    ):
        with caplog.at_level(logging.WARNING):
            chunks_path = pdf_conv._save_chunks(doc, tmp_path, opts)

    assert chunks_path is not None
    assert chunks_path.exists()
    content = chunks_path.read_text(encoding="utf-8")
    assert "オフライン環境でもチャンク生成を継続する。" in content
    assert "falling back to HierarchicalChunker" in caplog.text


def test_options_from_dict_ocr_lang_normalization():
    """from_dict() が文字列や None の ocr_lang をタプルへ正規化することを検証する。"""
    opts_str = converter.DocumentConversionOptions.from_dict({"ocr_lang": "ja, en , "})
    assert opts_str.ocr_lang == ("ja", "en")

    opts_none = converter.DocumentConversionOptions.from_dict({"ocr_lang": None})
    assert opts_none.ocr_lang == ()

    opts_list = converter.DocumentConversionOptions.from_dict({"ocr_lang": ["ja", "en"]})
    assert opts_list.ocr_lang == ("ja", "en")


def test_chunks_uses_artifacts_path_for_hf_tokenizer(tmp_path):
    """artifacts_path 設定時に HuggingFaceTokenizer.from_pretrained へ artifacts_path が渡されることを検証する。"""
    doc = DoclingDocument(name="artifacts_chunk_doc")
    doc.add_heading(text="ローカルキャッシュ章", level=1)
    doc.add_text(label="text", text="artifacts_path からトークナイザを読み込む。")

    artifacts_dir = tmp_path / "models"
    artifacts_dir.mkdir()
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    pdf_conv = converter.PDFConverter.__new__(converter.PDFConverter)
    opts = converter.DocumentConversionOptions(
        emit_chunks=True,
        artifacts_path=str(artifacts_dir),
        allow_absolute_output_dir=True,
    )

    mock_chunk = type("Chunk", (), {"text": "チャンク本文", "meta": type("Meta", (), {"headings": ["ローカルキャッシュ章"], "doc_items": []})()})()
    mock_chunker_instance = type(
        "MockHybridChunker",
        (),
        {
            "chunk": lambda self, dl_doc: [mock_chunk],
            "contextualize": lambda self, chunk: chunk.text,
        },
    )()

    with (
        patch(
            "docling_core.transforms.chunker.tokenizer.huggingface.HuggingFaceTokenizer.from_pretrained",
            return_value="mock-tokenizer",
        ) as mock_from_pretrained,
        patch(
            "docling_core.transforms.chunker.hybrid_chunker.HybridChunker",
            return_value=mock_chunker_instance,
        ) as mock_hybrid_cls,
    ):
        chunks_path = pdf_conv._save_chunks(doc, out_dir, opts)

    mock_from_pretrained.assert_called_once_with(
        model_name="sentence-transformers/all-MiniLM-L6-v2",
        max_tokens=512,
        artifacts_path=str(artifacts_dir),
    )
    mock_hybrid_cls.assert_called_once_with(tokenizer="mock-tokenizer")
    assert chunks_path is not None and chunks_path.exists()
    assert "チャンク本文" in chunks_path.read_text(encoding="utf-8")


def test_chunks_artifacts_path_runtime_error_fallback(tmp_path, caplog):
    """artifacts_path 設定時に RuntimeError が発生しても HierarchicalChunker へフォールバックすることを検証する。"""
    doc = DoclingDocument(name="artifacts_err_doc")
    doc.add_heading(text="フォールバック章", level=1)
    doc.add_text(label="text", text="破損トークナイザ時はフォールバックする。")

    pdf_conv = converter.PDFConverter.__new__(converter.PDFConverter)
    opts = converter.DocumentConversionOptions(
        emit_chunks=True,
        artifacts_path=str(tmp_path / "broken_models"),
        chunk_max_tokens=0,
        allow_absolute_output_dir=True,
    )

    with patch(
        "docling_core.transforms.chunker.tokenizer.huggingface.HuggingFaceTokenizer.from_pretrained",
        side_effect=RuntimeError("corrupted tokenizer artifacts"),
    ) as mock_from_pretrained:
        with caplog.at_level(logging.WARNING):
            chunks_path = pdf_conv._save_chunks(doc, tmp_path, opts)

    # chunk_max_tokens=0 の場合は自動解決のため max_tokens=None が渡される
    mock_from_pretrained.assert_called_once_with(
        model_name="sentence-transformers/all-MiniLM-L6-v2",
        max_tokens=None,
        artifacts_path=str(tmp_path / "broken_models"),
    )
    assert chunks_path is not None and chunks_path.exists()
    assert "破損トークナイザ時はフォールバックする。" in chunks_path.read_text(encoding="utf-8")
    assert "falling back to HierarchicalChunker" in caplog.text
