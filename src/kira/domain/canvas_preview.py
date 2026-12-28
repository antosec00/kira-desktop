"""Self-contained HTML and SVG documents for the Canvas preview."""

import html
import math
import re
import xml.etree.ElementTree as ET

# Saved project tabs accept 2 MiB. Artifact revisions have a smaller bound.
MAX_PREVIEW_CHARS = 2 * 1024 * 1024
_SVG_NS = "http://www.w3.org/2000/svg"
_XLINK = "{http://www.w3.org/1999/xlink}href"
_SHAPES = {"rect", "circle", "ellipse", "line", "polyline", "polygon", "path"}
_ELEMENTS = _SHAPES | {"svg", "g", "a", "defs", "symbol", "use", "text", "tspan", "title", "desc",
                       "linearGradient", "radialGradient", "stop", "clipPath", "marker"}
_PAINT = {"color", "fill", "stroke", "stop-color"}
_REFERENCES = {"clip-path", "marker-start", "marker-mid", "marker-end"}
_ATTRIBUTES = {
    "id", "viewBox", "preserveAspectRatio", "transform", "d", "points", "width", "height",
    "x", "y", "x1", "y1", "x2", "y2", "rx", "ry", "cx", "cy", "r", "fx", "fy", "dx", "dy",
    "stroke-width", "stroke-linecap", "stroke-linejoin", "stroke-miterlimit", "stroke-dasharray",
    "stroke-dashoffset", "stroke-opacity", "fill-opacity", "fill-rule", "clip-rule", "opacity",
    "font-family", "font-size", "font-style", "font-weight", "text-anchor", "dominant-baseline",
    "gradientUnits", "gradientTransform", "spreadMethod", "offset", "stop-opacity",
    "clipPathUnits", "refX", "refY", "markerUnits", "markerWidth", "markerHeight", "orient",
    "display", "visibility", "vector-effect",
}
_FRAGMENT = re.compile(r"#[a-zA-Z_][\w.-]*", re.ASCII)
_LOCAL_PAINT = re.compile(r"url\(\s*(#[a-zA-Z_][\w.-]*)\s*\)", re.ASCII)
_COLOR = re.compile(r"(?:#[\da-fA-F]{3,8}|[a-zA-Z]+|(?:rgb|hsl)a?\([\d.,%+\s/-]+\))", re.ASCII)
_PLAIN = re.compile(r"[a-zA-Z0-9_+#.,()%\s-]*", re.ASCII)


def _svg_tag(name: str) -> str:
    return name.removeprefix("{" + _SVG_NS + "}")


class _DrawingTree(ET.TreeBuilder):
    def __init__(self) -> None:
        super().__init__()
        self.depth = self.count = 0

    def start(self, tag: str, attrs: dict[str, str]) -> ET.Element:
        self.depth += 1
        self.count += 1
        if self.depth > 64 or self.count > 8192:
            raise ValueError("SVG exceeds the drawing limits")
        return super().start(tag, attrs)

    def end(self, tag: str) -> ET.Element:
        self.depth -= 1
        return super().end(tag)

    def doctype(self, name: str, pubid: str | None, system: str | None) -> None:
        raise ValueError("SVG document type declarations are unsupported")


def _svg_attribute(name: str, value: str) -> bool:
    if name in _PAINT:
        return bool(_COLOR.fullmatch(value) or _LOCAL_PAINT.fullmatch(value))
    if name in _REFERENCES:
        return value == "none" or bool(_LOCAL_PAINT.fullmatch(value))
    return name in _ATTRIBUTES and bool(_PLAIN.fullmatch(value)) and "url" not in value.lower()


def _svg_element(node: ET.Element, shape_ids: set[str]) -> ET.Element | None:
    tag = _svg_tag(node.tag)
    if tag not in _ELEMENTS:
        return None
    attributes: dict[str, str] = {}
    if tag == "use":
        ref = node.get("href") or node.get(_XLINK) or ""
        # A use may reference a shape; group-to-group expansion is unbounded.
        if not _FRAGMENT.fullmatch(ref) or ref[1:] not in shape_ids:
            return None
        attributes["xlink:href"] = ref
    for name, value in node.attrib.items():
        if _svg_attribute(name, value):
            attributes[name] = value
    for declaration in node.get("style", "").split(";"):
        name, _, value = declaration.partition(":")
        name, value = name.strip(), value.strip()
        if name != "id" and _svg_attribute(name, value):
            attributes[name] = value
    result = ET.Element("g" if tag == "a" else tag, attributes)
    result.text = node.text
    for child in node:
        element = _svg_element(child, shape_ids)
        if element is not None:
            element.tail = child.tail
            result.append(element)
    return result


def _svg_dimensions(root: ET.Element) -> None:
    """Keep intrinsic rasterization bounded while retaining the drawing's coordinate system."""
    def dimension(name: str, default: float) -> float:
        try:
            number = float(root.get(name, "").removesuffix("px"))
        except ValueError:
            return default
        return number if math.isfinite(number) and number > 0 else default

    try:
        x, y, box_width, box_height = (float(value) for value in root.get("viewBox", "").replace(",", " ").split())
        if not all(math.isfinite(value) for value in (x, y, box_width, box_height)) or min(box_width, box_height) <= 0:
            raise ValueError
    except ValueError:
        box_width, box_height = dimension("width", 760), dimension("height", 440)
        root.set("viewBox", f"0 0 {box_width:g} {box_height:g}")
    width, height = dimension("width", box_width), dimension("height", box_height)
    scale = min(1.0, 2048 / max(width, height))
    root.set("width", str(max(1, round(width * scale))))
    root.set("height", str(max(1, round(height * scale))))


def drawing_svg(source: str) -> str | None:
    """Copy bounded SVG drawing primitives into a fresh XML document."""
    if len(source) > MAX_PREVIEW_CHARS:
        return None
    try:
        root = ET.fromstring(source, parser=ET.XMLParser(target=_DrawingTree()))
    except (ET.ParseError, ValueError):
        return None
    if _svg_tag(root.tag) != "svg":
        return None
    seen: set[str] = set()
    ids: set[str] = set()
    for node in root.iter():
        name = node.get("id")
        if name:
            if name in seen:
                ids.discard(name)
            elif _svg_tag(node.tag) in _SHAPES and not len(node):
                ids.add(name)
            seen.add(name)
    safe = _svg_element(root, ids)
    assert safe is not None
    safe.set("xmlns", _SVG_NS)
    safe.set("xmlns:xlink", "http://www.w3.org/1999/xlink")
    _svg_dimensions(safe)
    return ET.tostring(safe, encoding="unicode")


_CSP = ("default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval' blob:; style-src 'unsafe-inline'; "
        "img-src data: blob:; font-src data:; media-src data: blob:; connect-src 'none'; "
        "worker-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; ")


def inline_preview_url(url: str) -> bool:
    return url in {"about:blank", "about:srcdoc"} or url.startswith(("data:", "blob:"))


def preview_filename(artifact_id: str, revision: int, kind: str) -> str:
    identifier = re.sub(r"[^A-Za-z0-9_.-]", "_", artifact_id)[:64]
    generation = "-isolated" if kind in {"svg", "html"} else ""
    return f"{identifier}-r{revision}{generation}.svg"


def _policy(frames: str) -> str:
    return '<meta http-equiv="Content-Security-Policy" content="' + _CSP + 'frame-src ' + frames + '">'


def html_preview_document(source: str) -> str:
    """Keep authored HTML in a script-capable frame with its own opaque origin."""
    default_style = ("<style>*,*::before,*::after{box-sizing:border-box}"
                     "body{margin:0;padding:28px;font:16px/1.5 system-ui,sans-serif;"
                     "background:#0f172a;color:#f8fafc}"
                     "button,input,textarea,select{font:inherit}</style>")
    # Full documents retain their own background and layout. Fragments get the Canvas defaults.
    inner = '<!doctype html><meta charset="utf-8">' + _policy("'none'")
    if "<html" not in source[:1024].lower() and "<!doctype" not in source[:1024].lower():
        inner += default_style
    inner += source[:MAX_PREVIEW_CHARS]
    return ('<!doctype html><html><head><meta charset="utf-8">' + _policy("about:") +
            '<style>html,body,iframe{border:0;margin:0;width:100%;height:100%;display:block}</style></head>'
            '<body><iframe sandbox="allow-scripts" referrerpolicy="no-referrer" srcdoc="' +
            html.escape(inner, quote=True) + '"></iframe></body></html>')
