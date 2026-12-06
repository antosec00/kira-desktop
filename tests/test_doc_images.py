"""The documentation shows existing, reviewed images, in the language of each chapter."""

import re
import runpy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
IMAGES = ROOT / "docs" / "images"
REFERENCE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)\)|<img\s[^>]*src=\"([^\"]+)\"")
DOCUMENTS = sorted([*ROOT.glob("README*.md"), *(ROOT / "docs").rglob("*.md")])


def image_references(document: Path) -> list[Path]:
    text = document.read_text(encoding="utf-8")
    targets = (markdown or html for markdown, html in REFERENCE.findall(text))
    return [(document.parent / target).resolve() for target in targets
            if not target.startswith(("http://", "https://"))]


def english_variant(image: Path) -> Path:
    return image.with_name(f"{image.stem}-en{image.suffix}")


@pytest.mark.parametrize("document", DOCUMENTS, ids=lambda path: str(path.relative_to(ROOT)))
def test_referenced_images_exist(document):
    missing = [str(image) for image in image_references(document) if not image.is_file()]
    assert not missing


def test_english_guide_uses_the_english_variant_of_each_image():
    italian = []
    for document in (ROOT / "docs" / "en").glob("*.md"):
        for image in image_references(document):
            if english_variant(image).is_file():
                italian.append(f"{document.name}: {image.name}")
    assert not italian, "use the -en variant: " + ", ".join(italian)
    shown = {image for document in (ROOT / "docs" / "en").glob("*.md")
             for image in image_references(document)}
    assert shown, "the English guide shows no image"


def test_every_documentation_image_is_reviewed():
    reviewed = runpy.run_path(str(ROOT / "scripts" / "check_public_tree.py"))["REVIEWED_BINARY"]
    images = {f"docs/images/{path.name}" for path in IMAGES.iterdir() if path.is_file()}
    assert images <= set(reviewed)
