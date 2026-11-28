"""Phase 3（VLM中間表現統合・VlmPipeline対応・PAGE_BREAK_RE検証）のテスト。"""

import json
from unittest.mock import MagicMock, patch

from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import VlmPipelineOptions
from docling.pipeline.vlm_pipeline import VlmPipeline
from docling_core.types.doc import DoclingDocument, ImageRef, PictureMeta
from PIL import Image

from src.docling_lib import cli, converter, server


def test_vlm_captions_written_back_to_picture_meta_and_chunks(tmp_path):
    """VLMキャプションが PictureItem.meta.description に書き戻され、export_to_dict と chunks.jsonl に反映されることを検証する。"""
    doc = DoclingDocument(name="vlm_meta_doc")
    doc.add_heading(text="図表セクション", level=1)
    img = Image.new("RGB", (32, 32), color="blue")
    pic = doc.add_picture(image=ImageRef.from_pil(image=img, dpi=72))

    pdf_conv = converter.PDFConverter.__new__(converter.PDFConverter)
    opts = converter.DocumentConversionOptions(
        vlm_enabled=True,
        vlm_provider="ollama",
        vlm_model="qwen2-vl:2b",
        emit_chunks=True,
        allow_absolute_output_dir=True,
    )
    pdf_conv.options = opts
    pdf_conv.doc_converter = MagicMock()

    with patch.object(
        pdf_conv,
        "_prefetch_vlm_captions",
        return_value={pic.self_ref: "青い正方形のテスト図表です。"},
    ):
        out_md = pdf_conv._save_markdown(doc, tmp_path, opts, slug="vlm-meta")

    assert out_md.exists()
    assert pic.meta is not None
    assert pic.meta.description is not None
    assert pic.meta.description.text == "青い正方形のテスト図表です。"
    assert pic.meta.description.created_by == "ollama:qwen2-vl:2b"

    exported = doc.export_to_dict()
    assert "青い正方形のテスト図表です。" in json.dumps(exported, ensure_ascii=False)

    chunks_path = tmp_path / "chunks.jsonl"
    assert chunks_path.exists()
    chunks_content = chunks_path.read_text(encoding="utf-8")
    assert "青い正方形のテスト図表です。" in chunks_content


def test_vlm_pipeline_selection_and_pool_separation(monkeypatch):
    """pipeline='vlm' 指定時に VlmPipeline / VlmPipelineOptions が構成され、プールキーが分離されることを検証する。"""
    pdf_conv = converter.PDFConverter.__new__(converter.PDFConverter)
    vlm_opts_cfg = converter.DocumentConversionOptions(
        pipeline="vlm",
        document_timeout=60.0,
        image_scale=1.5,
    )
    pdf_conv.options = vlm_opts_cfg

    vlm_pipeline_opts = pdf_conv._configure_vlm_pipeline_options(vlm_opts_cfg)
    assert isinstance(vlm_pipeline_opts, VlmPipelineOptions)
    assert vlm_pipeline_opts.document_timeout == 60.0
    assert vlm_pipeline_opts.images_scale == 1.5

    fmt_opts = pdf_conv._get_format_options(vlm_pipeline_opts, vlm_opts_cfg)
    assert fmt_opts[InputFormat.PDF].pipeline_cls is VlmPipeline
    assert fmt_opts[InputFormat.PDF].pipeline_options is vlm_pipeline_opts
    assert fmt_opts[InputFormat.IMAGE].pipeline_cls is VlmPipeline
    assert fmt_opts[InputFormat.IMAGE].pipeline_options is vlm_pipeline_opts

    # ThreadSafeModelPool のキャッシュキーが standard と vlm で分離されること
    created: list[str] = []

    class DummyConverter:
        def __init__(self, options):
            created.append(options.pipeline)
            self.options = options

    monkeypatch.setattr(converter, "PDFConverter", DummyConverter)
    pool = converter.ThreadSafeModelPool(max_size=4)
    c_std = pool.get_converter(converter.DocumentConversionOptions(pipeline="standard"))
    c_vlm = pool.get_converter(converter.DocumentConversionOptions(pipeline="vlm"))
    assert c_std is not c_vlm
    assert created == ["standard", "vlm"]


def test_phase3_cli_and_server_pipeline_option():
    """CLI と FastAPI が pipeline='vlm' を正しく受け取れることを検証する。"""
    parser = cli.setup_parser()
    parsed = parser.parse_args(["doc.pdf", "--pipeline", "vlm"])
    assert parsed.pipeline == "vlm"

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
        pipeline="vlm",
    )
    opts = server._build_conversion_options(req)
    assert opts.pipeline == "vlm"


def test_vlm_pipeline_timeout_disabled_and_existing_picture_meta_preserved():
    """VlmPipeline で document_timeout <= 0 時に None となること、既存 PictureMeta を維持して description 更新できることを検証する。"""
    pdf_conv = converter.PDFConverter.__new__(converter.PDFConverter)
    vlm_opts = pdf_conv._configure_vlm_pipeline_options(
        converter.DocumentConversionOptions(pipeline="vlm", document_timeout=0.0)
    )
    assert vlm_opts.document_timeout is None

    doc = DoclingDocument(name="existing_meta")
    img = Image.new("RGB", (16, 16), color="red")
    pic = doc.add_picture(image=ImageRef.from_pil(image=img, dpi=72))
    existing_meta = PictureMeta()
    pic.meta = existing_meta

    opts = converter.DocumentConversionOptions(
        vlm_enabled=True, vlm_provider="openai", vlm_model="gpt-4o"
    )
    pdf_conv._apply_vlm_captions_to_document(
        doc, {pic.self_ref: "赤い正方形の図表"}, opts
    )
    assert pic.meta is existing_meta
    assert pic.meta.description is not None
    assert pic.meta.description.text == "赤い正方形の図表"
    assert pic.meta.description.created_by == "openai:gpt-4o"
