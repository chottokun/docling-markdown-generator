"""Phase 1 アップグレード（timeout, ConversionStatus, format分離, ロック縮小, lifespan）の検証テスト。"""

import logging
from unittest.mock import MagicMock, patch

import pytest
from docling.datamodel.base_models import ConversionStatus, InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling_core.types.doc import DoclingDocument
from fastapi.testclient import TestClient

from src.docling_lib import cli, converter, server


def test_document_timeout_pipeline_configuration():
    """document_timeout が正の値なら設定され、0以下または None なら無効化されることを検証する。"""
    pdf_conv = converter.PDFConverter.__new__(converter.PDFConverter)

    opts_valid = converter.DocumentConversionOptions(document_timeout=45.0)
    pipeline_valid = pdf_conv._configure_pipeline_options(opts_valid)
    assert pipeline_valid.document_timeout == 45.0

    opts_zero = converter.DocumentConversionOptions(document_timeout=0.0)
    pipeline_zero = pdf_conv._configure_pipeline_options(opts_zero)
    assert pipeline_zero.document_timeout is None

    opts_negative = converter.DocumentConversionOptions(document_timeout=-5.0)
    pipeline_negative = pdf_conv._configure_pipeline_options(opts_negative)
    assert pipeline_negative.document_timeout is None

    opts_none = converter.DocumentConversionOptions(document_timeout=None)
    pipeline_none = pdf_conv._configure_pipeline_options(opts_none)
    assert pipeline_none.document_timeout is None


def test_document_timeout_cli_and_options_roundtrip():
    """CLI パーサおよび DocumentConversionOptions のシリアライズで document_timeout が保持されることを検証する。"""
    parser = cli.setup_parser()
    parsed = parser.parse_args(["sample.pdf", "--document-timeout", "75.5"])
    assert parsed.document_timeout == 75.5

    opts = converter.DocumentConversionOptions(document_timeout=75.5)
    d = opts.to_dict()
    assert d["document_timeout"] == 75.5
    restored = converter.DocumentConversionOptions.from_dict(d)
    assert restored.document_timeout == 75.5


def test_document_timeout_server_request_schema():
    """FastAPI 依存関数 get_conversion_request が document_timeout を受け取れることを検証する。"""
    req = server.get_conversion_request(
        table_format="html",
        include_page_breaks=False,
        include_kv_extraction=False,
        vlm_enabled=False,
        vlm_provider="ollama",
        vlm_api_key="",
        vlm_model="qwen2-vl:2b",
        vlm_prompt="desc",
        vlm_max_concurrent=5,
        num_threads=4,
        document_timeout=30.0,
        cuda_use_flash_attention=False,
        math_inline_delim="auto",
        math_block_delim="auto",
        math_block_newline="auto",
    )
    assert req.document_timeout == 30.0
    opts = server._build_conversion_options(req)
    assert opts.document_timeout == 30.0


def test_conversion_status_failure_and_partial_success(tmp_path, caplog):
    """ConversionStatus.FAILURE と PARTIAL_SUCCESS のハンドリングを検証する。"""
    input_file = tmp_path / "sample.pdf"
    input_file.write_bytes(b"%PDF-1.4 dummy")
    output_dir = tmp_path / "out"

    pdf_conv = converter.PDFConverter.__new__(converter.PDFConverter)
    pdf_conv.options = converter.DocumentConversionOptions(
        allow_absolute_output_dir=True
    )
    pdf_conv.doc_converter = MagicMock()

    # FAILURE ケース: None を返しエラーログを記録する
    failure_result = MagicMock()
    failure_result.status = ConversionStatus.FAILURE
    failure_result.errors = ["parse error"]
    pdf_conv.doc_converter.convert.return_value = failure_result

    with caplog.at_level(logging.ERROR):
        res_fail = pdf_conv.convert(input_file, output_dir)
    assert res_fail is None
    assert "Document conversion failed" in caplog.text

    # PARTIAL_SUCCESS ケース: 警告ログと Frontmatter に partial_success を記録する
    caplog.clear()
    doc = DoclingDocument(name="partial_doc")
    doc.add_text(label="text", text="部分的な本文")
    partial_result = MagicMock()
    partial_result.status = ConversionStatus.PARTIAL_SUCCESS
    partial_result.errors = ["page 2 timeout"]
    partial_result.document = doc
    pdf_conv.doc_converter.convert.return_value = partial_result

    with caplog.at_level(logging.WARNING):
        res_partial = pdf_conv.convert(input_file, output_dir)
    assert res_partial is not None
    assert res_partial.exists()
    content = res_partial.read_text(encoding="utf-8")
    assert "conversion_status: partial_success" in content
    assert "Document conversion partially succeeded" in caplog.text


def test_enhanced_converter_conversion_status(tmp_path):
    """EnhancedDoclingConverter でも FAILURE / PARTIAL_SUCCESS が正しく扱われることを検証する。"""
    input_file = tmp_path / "sample.pdf"
    input_file.write_bytes(b"%PDF-1.4 dummy")

    pdf_conv = converter.PDFConverter.__new__(converter.PDFConverter)
    pdf_conv.options = converter.DocumentConversionOptions()
    pdf_conv.doc_converter = MagicMock()
    enhanced = converter.EnhancedDoclingConverter(docling_converter=pdf_conv)

    failure_result = MagicMock()
    failure_result.status = ConversionStatus.FAILURE
    failure_result.errors = ["fatal error"]
    pdf_conv.doc_converter.convert.return_value = failure_result

    with pytest.raises(RuntimeError, match="Document conversion failed"):
        enhanced.convert_to_markdown(input_file)

    doc = DoclingDocument(name="partial_enhanced")
    doc.add_text(label="text", text="一部テキスト")
    partial_result = MagicMock()
    partial_result.status = ConversionStatus.PARTIAL_SUCCESS
    partial_result.errors = ["warning"]
    partial_result.document = doc
    pdf_conv.doc_converter.convert.return_value = partial_result

    md = enhanced.convert_to_markdown(input_file)
    assert "conversion_status: partial_success" in md


def test_get_format_options_separation():
    """PDF/IMAGE のみに PdfPipelineOptions が渡され、VTT 誤マッピングが削除されていることを検証する。"""
    pdf_conv = converter.PDFConverter.__new__(converter.PDFConverter)
    pdf_opts = PdfPipelineOptions()

    format_opts = pdf_conv._get_format_options(pdf_opts)

    assert format_opts[InputFormat.PDF].pipeline_options is pdf_opts
    assert format_opts[InputFormat.IMAGE].pipeline_options is pdf_opts

    for fmt in (
        InputFormat.DOCX,
        InputFormat.PPTX,
        InputFormat.XLSX,
        InputFormat.HTML,
        InputFormat.MD,
        InputFormat.EMAIL,
        InputFormat.EPUB,
        InputFormat.LATEX,
        InputFormat.XML_XBRL,
    ):
        assert fmt in format_opts
        assert format_opts[fmt].pipeline_options is not pdf_opts

    assert InputFormat.VTT not in format_opts


def test_process_pdf_does_not_hold_converter_lock_during_convert(tmp_path):
    """process_pdf() が convert() 実行中に _converter_lock を保持しないことを検証する。"""
    input_file = tmp_path / "doc.pdf"
    input_file.write_bytes(b"%PDF-1.4 dummy")
    output_dir = tmp_path / "out"

    lock_states: list[bool] = []

    mock_shared_converter = MagicMock()

    def fake_convert(pdf_path, out_dir, opts):
        lock_states.append(converter._converter_lock.locked())
        out_dir.mkdir(parents=True, exist_ok=True)
        out_md = out_dir / "processed_document.md"
        out_md.write_text("# ok", encoding="utf-8")
        return out_md

    mock_shared_converter.convert.side_effect = fake_convert

    with patch.object(
        converter, "_get_or_create_converter", return_value=mock_shared_converter
    ):
        opts = converter.DocumentConversionOptions(allow_absolute_output_dir=True)
        res = converter.process_pdf(input_file, output_dir, options=opts)

    assert res is not None
    assert lock_states == [False]


def test_fastapi_lifespan_calls_shutdown_process_pool():
    """FastAPI アプリの lifespan 終了時に shutdown_process_pool が呼ばれることを検証する。"""
    with patch("src.docling_lib.converter.shutdown_process_pool") as mock_shutdown:
        test_app = server.create_app()
        with TestClient(test_app) as client:
            resp = client.get("/")
            assert resp.status_code == 200
        mock_shutdown.assert_called_once()


def test_process_pdf_explicit_converter_conversion_status(tmp_path):
    """process_pdf() に明示的 converter を渡した場合でも FAILURE / PARTIAL_SUCCESS が正しく処理されることを検証する。"""
    input_file = tmp_path / "explicit.pdf"
    input_file.write_bytes(b"%PDF-1.4 dummy")
    output_dir = tmp_path / "out"

    mock_shared = MagicMock()
    mock_explicit = MagicMock()

    failure_res = MagicMock()
    failure_res.status = ConversionStatus.FAILURE
    failure_res.errors = ["explicit failure"]
    mock_explicit.convert.return_value = failure_res

    with patch.object(converter, "_get_or_create_converter", return_value=mock_shared):
        opts = converter.DocumentConversionOptions(allow_absolute_output_dir=True)
        res_fail = converter.process_pdf(
            input_file, output_dir, options=opts, converter=mock_explicit
        )
    assert res_fail is None
    mock_shared._save_markdown.assert_not_called()

    partial_res = MagicMock()
    partial_res.status = ConversionStatus.PARTIAL_SUCCESS
    partial_res.errors = ["partial warning"]
    partial_res.document = DoclingDocument(name="explicit_partial")
    mock_explicit.convert.return_value = partial_res
    mock_shared._save_markdown.return_value = output_dir / "processed_document.md"

    with patch.object(converter, "_get_or_create_converter", return_value=mock_shared):
        res_partial = converter.process_pdf(
            input_file, output_dir, options=opts, converter=mock_explicit
        )
    assert res_partial == output_dir / "processed_document.md"
    assert mock_shared._save_markdown.call_args.kwargs["conversion_status"] == "partial_success"
