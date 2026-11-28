from unittest.mock import MagicMock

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
    # 30/3.0 + 10.0 = 20.0, 60/3.0 + 20.0 = 40.0
    bbox = cell.rect.to_bounding_box()
    assert abs(bbox.l - 20.0) < 1e-6
    assert abs(bbox.t - 40.0) < 1e-6
    assert abs(bbox.r - 60.0) < 1e-6
    assert abs(bbox.b - 50.0) < 1e-6
