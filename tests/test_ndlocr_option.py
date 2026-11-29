from unittest.mock import MagicMock

import httpx
import pytest
from docling.datamodel.accelerator_options import AcceleratorOptions
from docling.datamodel.pipeline_options import OcrMode
from docling_core.types.doc import BoundingBox, CoordOrigin
from PIL import Image

from docling_lib import converter
from docling_lib.cli import setup_parser
from docling_lib.ocr_ndlocr import NdlOcrModel, NdlOcrOptions, ocr_engines


def test_build_ocr_options_ndlocr():
    opts = converter.DocumentConversionOptions(
        ocr_engine="ndlocr",
        ndlocr_endpoint="http://127.0.0.1:8001/v1/ocr",
        ndlocr_timeout=45.0,
        ndlocr_character_inclusion=True,
    )
    ocr_opts = converter._build_ocr_options(opts)
    assert isinstance(ocr_opts, NdlOcrOptions)
    assert ocr_opts.mode == OcrMode.FULL_PAGE
    assert ocr_opts.endpoint == "http://127.0.0.1:8001/v1/ocr"
    assert ocr_opts.timeout == 45.0
    assert ocr_opts.character_inclusion is True


def test_pipeline_options_enables_external_plugins_for_ndlocr(monkeypatch):
    monkeypatch.setattr(converter, "is_cuda_compatible", lambda: False)
    dummy = converter.PDFConverter.__new__(converter.PDFConverter)

    pipe_ndl = dummy._configure_pipeline_options(
        converter.DocumentConversionOptions(ocr_engine="ndlocr")
    )
    assert pipe_ndl.allow_external_plugins is True
    assert isinstance(pipe_ndl.ocr_options, NdlOcrOptions)

    pipe_auto = dummy._configure_pipeline_options(
        converter.DocumentConversionOptions(ocr_engine="auto")
    )
    assert pipe_auto.allow_external_plugins is False


def test_cli_parser_accepts_ndlocr():
    parser = setup_parser()
    parsed = parser.parse_args(["sample.pdf", "--ocr-engine", "ndlocr"])
    assert parsed.ocr_engine == "ndlocr"


def test_ocr_engines_entrypoint():
    reg = ocr_engines()
    assert reg == {"ocr_engines": [NdlOcrModel]}


def test_ndlocr_model_maps_bounding_boxes(monkeypatch):
    opts = NdlOcrOptions(endpoint="http://127.0.0.1:8001/v1/ocr", character_inclusion=True)
    model = NdlOcrModel(
        enabled=True,
        artifacts_path=None,
        options=opts,
        accelerator_options=AcceleratorOptions(),
    )

    mock_resp = MagicMock()
    mock_resp.json.return_value = {
        "pages": [
            {
                "lines": [
                    {
                        "text": "テスト行",
                        "confidence": 0.98,
                        "boundingBox": [[30, 60], [150, 60], [150, 90], [30, 90]],
                    }
                ]
            }
        ]
    }
    mock_post = MagicMock(return_value=mock_resp)
    monkeypatch.setattr(model._client, "post", mock_post)

    rect = BoundingBox(l=10.0, t=20.0, r=200.0, b=300.0, coord_origin=CoordOrigin.TOPLEFT)
    monkeypatch.setattr(model, "get_ocr_rects", lambda page: [rect])
    captured_cells = []
    monkeypatch.setattr(
        model,
        "post_process_cells",
        lambda cells, page, conv_res: captured_cells.extend(cells),
    )

    backend = MagicMock()
    backend.is_valid.return_value = True
    backend.get_page_image.return_value = Image.new("RGB", (100, 100), "white")
    page = MagicMock()
    page._backend = backend
    conv_res = MagicMock()

    list(model(conv_res, [page]))

    assert mock_post.call_count == 1
    call_kwargs = mock_post.call_args.kwargs
    assert call_kwargs["params"] == {
        "rich_markdown": "false",
        "table_structure": "false",
        "character_inclusion": "true",
    }
    assert len(captured_cells) == 1
    cell = captured_cells[0]
    assert cell.text == "テスト行"
    bbox = cell.rect.to_bounding_box()
    assert abs(bbox.l - 20.0) < 1e-6
    assert abs(bbox.t - 40.0) < 1e-6
    assert abs(bbox.r - 60.0) < 1e-6
    assert abs(bbox.b - 50.0) < 1e-6
    model.close()


def test_ndlocr_model_disabled_skips_http_call(monkeypatch):
    model = NdlOcrModel(
        enabled=False,
        artifacts_path=None,
        options=NdlOcrOptions(),
        accelerator_options=AcceleratorOptions(),
    )
    mock_post = MagicMock()
    monkeypatch.setattr(model._client, "post", mock_post)

    page = MagicMock()
    out = list(model(MagicMock(), [page]))
    assert out == [page]
    mock_post.assert_not_called()
    model.close()


def test_ndlocr_model_propagates_http_error(monkeypatch):
    model = NdlOcrModel(
        enabled=True,
        artifacts_path=None,
        options=NdlOcrOptions(endpoint="http://127.0.0.1:8001/v1/ocr"),
        accelerator_options=AcceleratorOptions(),
    )
    monkeypatch.setattr(
        model._client,
        "post",
        MagicMock(side_effect=httpx.ConnectError("connection refused")),
    )
    rect = BoundingBox(l=0.0, t=0.0, r=100.0, b=100.0, coord_origin=CoordOrigin.TOPLEFT)
    monkeypatch.setattr(model, "get_ocr_rects", lambda page: [rect])

    backend = MagicMock()
    backend.is_valid.return_value = True
    backend.get_page_image.return_value = Image.new("RGB", (50, 50), "white")
    page = MagicMock()
    page._backend = backend

    with pytest.raises(httpx.ConnectError):
        list(model(MagicMock(), [page]))
    model.close()


def test_model_pool_cache_separates_ndlocr_options(monkeypatch):
    created: list[tuple[str, bool]] = []

    class DummyPDFConverter:
        def __init__(self, options):
            created.append((options.ndlocr_endpoint, options.ndlocr_character_inclusion))
            self.options = options

    monkeypatch.setattr(converter, "PDFConverter", DummyPDFConverter)
    pool = converter.ThreadSafeModelPool(max_size=4)

    opt_a = converter.DocumentConversionOptions(
        ocr_engine="ndlocr",
        ndlocr_endpoint="http://127.0.0.1:8001/v1/ocr",
        ndlocr_character_inclusion=False,
    )
    opt_b = converter.DocumentConversionOptions(
        ocr_engine="ndlocr",
        ndlocr_endpoint="http://127.0.0.1:8002/v1/ocr",
        ndlocr_character_inclusion=False,
    )
    opt_c = converter.DocumentConversionOptions(
        ocr_engine="ndlocr",
        ndlocr_endpoint="http://127.0.0.1:8002/v1/ocr",
        ndlocr_character_inclusion=True,
    )

    c_a1 = pool.get_converter(opt_a)
    c_a2 = pool.get_converter(opt_a)
    c_b = pool.get_converter(opt_b)
    c_c = pool.get_converter(opt_c)

    assert c_a1 is c_a2
    assert c_a1 is not c_b
    assert c_b is not c_c
    assert len(created) == 3


def test_encode_image_within_limit_falls_back_to_jpeg_and_resizes():
    from docling_lib.ocr_ndlocr import _encode_image_within_limit

    img = Image.new("RGB", (600, 600))
    px = img.load()
    for y in range(600):
        for x in range(600):
            px[x, y] = ((x * 37 + y * 91) % 256, (x * 73 ^ y * 19) % 256, (x * y + 17) % 256)

    data, fname, ctype, ratio = _encode_image_within_limit(img, max_bytes=30_000)
    assert fname == "crop.jpg"
    assert ctype == "image/jpeg"
    assert len(data) <= 30_000
    assert 0 < ratio < 1.0


def test_docker_compose_ndlocr_override_schema():
    from pathlib import Path

    import yaml

    base = yaml.safe_load(Path("docker-compose.yml").read_text(encoding="utf-8"))
    override = yaml.safe_load(
        Path("docker-compose.ndlocr.yml").read_text(encoding="utf-8")
    )

    assert "docling-server" in base["services"]
    assert "ndlocr-api" in override["services"]
    assert "healthcheck" in override["services"]["ndlocr-api"]

    docling_ovr = override["services"]["docling-server"]
    assert docling_ovr["depends_on"]["ndlocr-api"]["condition"] == "service_healthy"
    assert (
        "DOCLING_NDLOCR_ENDPOINT=http://ndlocr-api:8000/v1/ocr"
        in docling_ovr["environment"]
    )
