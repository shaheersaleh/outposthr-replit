from __future__ import annotations

from pathlib import Path


def render_pdf_pages_to_png(
    content: bytes,
    output_dir: Path,
    *,
    dpi: int = 160,
    max_pages: int = 20,
    prefix: str = "page",
) -> list[Path]:
    if not content.startswith(b"%PDF"):
        raise RuntimeError("Resume preview is not a PDF.")

    try:
        import pypdfium2 as pdfium
    except ImportError as exc:  # pragma: no cover - exercised before deps install
        raise RuntimeError(
            "PDF renderer dependency is missing. Re-run the backend dependency install.",
        ) from exc

    document = pdfium.PdfDocument(content)
    try:
        page_count = len(document)
        if page_count < 1:
            raise RuntimeError("Resume PDF has no pages.")
        if page_count > max_pages:
            raise RuntimeError("Resume PDF has too many pages to preview.")

        output_dir.mkdir(parents=True, exist_ok=True)
        scale = dpi / 72
        rendered_pages: list[Path] = []
        for page_index in range(page_count):
            page = document[page_index]
            bitmap = None
            try:
                bitmap = page.render(scale=scale)
                image = bitmap.to_pil()
                if image.mode not in {"RGB", "RGBA"}:
                    image = image.convert("RGB")
                output_path = output_dir / f"{prefix}-{page_index + 1}.png"
                image.save(output_path, format="PNG")
                rendered_pages.append(output_path)
            finally:
                if bitmap is not None:
                    bitmap.close()
                page.close()
        return rendered_pages
    finally:
        document.close()
