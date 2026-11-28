import io
import logging
from collections.abc import Iterable
from pathlib import Path
from typing import Any, ClassVar

import httpx
from docling.datamodel.accelerator_options import AcceleratorOptions
from docling.datamodel.base_models import Page
from docling.datamodel.document import ConversionResult
from docling.datamodel.pipeline_options import OcrMode, OcrOptions
from docling.datamodel.settings import settings
from docling.models.base_ocr_model import BaseOcrModel
from docling.utils.profiling import TimeRecorder
from docling_core.types.doc import BoundingBox, BoundingRectangle, CoordOrigin, TextCell

from .config import (
    DOCLING_NDLOCR_CHARACTER_INCLUSION,
    DOCLING_NDLOCR_ENDPOINT,
    DOCLING_NDLOCR_TIMEOUT,
)
from .utils import sanitize_log_message

logger = logging.getLogger(__name__)


class NdlOcrOptions(OcrOptions):
    """Docling OCR options for calling an external api-ndlocr-lite HTTP server."""

    kind: ClassVar[str] = "ndlocr"
    lang: list[str] = ["ja"]
    mode: OcrMode = OcrMode.FULL_PAGE
    endpoint: str = DOCLING_NDLOCR_ENDPOINT
    timeout: float = DOCLING_NDLOCR_TIMEOUT
    character_inclusion: bool = DOCLING_NDLOCR_CHARACTER_INCLUSION


class NdlOcrModel(BaseOcrModel):
    """Docling OCR plugin delegating page/crop recognition to api-ndlocr-lite."""

    def __init__(
        self,
        enabled: bool,
        artifacts_path: Path | None,
        options: NdlOcrOptions,
        accelerator_options: AcceleratorOptions,
    ):
        super().__init__(
            enabled=enabled,
            artifacts_path=artifacts_path,
            options=options,
            accelerator_options=accelerator_options,
        )
        self.options: NdlOcrOptions
        self.scale = 3.0
        self._client = httpx.Client(timeout=self.options.timeout)

    def close(self) -> None:
        client = getattr(self, "_client", None)
        if client is not None and not client.is_closed:
            client.close()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:  # noqa: S110
            pass

    @classmethod
    def get_options_type(cls) -> type[OcrOptions]:
        return NdlOcrOptions

    def __call__(
        self, conv_res: ConversionResult, page_batch: Iterable[Page]
    ) -> Iterable[Page]:
        if not self.enabled:
            yield from page_batch
            return

        for page in page_batch:
            assert page._backend is not None
            if not page._backend.is_valid():
                yield page
                continue

            with TimeRecorder(conv_res, "ocr"):
                ocr_rects = self.get_ocr_rects(page)
                all_ocr_cells: list[TextCell] = []

                for ocr_rect in ocr_rects:
                    if ocr_rect.area() == 0:
                        continue
                    high_res_image = page._backend.get_page_image(
                        scale=self.scale, cropbox=ocr_rect
                    )
                    buf = io.BytesIO()
                    high_res_image.convert("RGB").save(buf, format="PNG")
                    del high_res_image

                    try:
                        resp = self._client.post(
                            self.options.endpoint,
                            params={
                                "rich_markdown": "false",
                                "table_structure": "false",
                                "character_inclusion": str(
                                    self.options.character_inclusion
                                ).lower(),
                            },
                            files={"file": ("crop.png", buf.getvalue(), "image/png")},
                        )
                        resp.raise_for_status()
                    except httpx.HTTPError as exc:
                        logger.error(
                            "NDLOCR API request failed (%s): %s",
                            sanitize_log_message(self.options.endpoint),
                            sanitize_log_message(exc),
                        )
                        raise

                    data = resp.json()
                    pages_data: list[dict[str, Any]] = data.get("pages") or []
                    lines = pages_data[0].get("lines", []) if pages_data else []
                    for ix, line in enumerate(lines):
                        pts = line["boundingBox"]
                        xs = [p[0] for p in pts]
                        ys = [p[1] for p in pts]
                        bbox = BoundingBox(
                            l=(min(xs) / self.scale) + ocr_rect.l,
                            t=(min(ys) / self.scale) + ocr_rect.t,
                            r=(max(xs) / self.scale) + ocr_rect.l,
                            b=(max(ys) / self.scale) + ocr_rect.t,
                            coord_origin=CoordOrigin.TOPLEFT,
                        )
                        all_ocr_cells.append(
                            TextCell(
                                index=ix,
                                text=line["text"],
                                orig=line["text"],
                                confidence=float(line.get("confidence", 1.0)),
                                from_ocr=True,
                                rect=BoundingRectangle.from_bounding_box(bbox),
                            )
                        )

                self.post_process_cells(all_ocr_cells, page, conv_res)

            if settings.debug.visualize_ocr:
                self.draw_ocr_rects_and_cells(conv_res, page, ocr_rects)

            yield page


def ocr_engines() -> dict[str, list[type[BaseOcrModel]]]:
    """Docling plugin entrypoint returning available OCR engine classes."""
    return {"ocr_engines": [NdlOcrModel]}
