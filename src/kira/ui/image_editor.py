"""Kira's picture editor stays bound to the provider of the originating chat.

The picture is one the model made, or a photo the user attached: in the composer, before
sending, or to a message already sent.

Every edit is an ordinary turn of the same chat. Its message is the real instruction, written
in the interface language; its pictures are explicit attachments; its cost, errors and
retries are the chat's own. The service prepares the selection and the canvas, checks the
turn and recomposes the answer. With the provider off the page opens, but nothing is sent.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QIODevice, QObject, QPointF, QSaveFile, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QBrush, QColor, QImage, QImageReader, QPainter

from kira.domain.contracts import Json
from kira.domain.image_edit import (
    MASK_TOOLS,
    MAX_IMAGES,
    MIN_REFERENCES,
    RECOMPOSED_TOOLS,
    TOOLS,
    available_tools,
    price_estimate,
    ratio_value,
    reference_limit,
)
from kira.service.image_edit import (
    MAX_POINTS,
    MAX_STROKES,
    PREPARED_KINDS,
    RATIO_TOLERANCE,
    model_scale,
)
from kira.service.image_edit_paint import dilate, render_mask, tinted
from kira.service.image_attachments import byte_target as image_byte_target
from kira.service.image_edit import strokes as checked_strokes
from kira.ui import model_catalog
from kira.ui.browser_frames import BrowserFrameStore
from kira.ui.metrics import money_text, share_text
from kira.ui.presentation import tr
from kira.ui.qt_properties import qt_property
from kira.ui.service_errors import attachment_error_text

if TYPE_CHECKING:
    from kira.ui.controller import Workspace

IMAGE_PROVIDERS = {"kira_cloud", "openai_api"}
#: The model Kira proposes when the one that made the picture cannot edit it.
PREFERRED_MODEL = "nano-banana-3"
#: Formats offered by Format, as in the examples the owner chose.
FORMATS = ("1:1", "4:3", "3:4", "16:9", "9:16", "21:9")
#: The tools in the order of the editor's column, with their icons.
TOOL_ICONS = (("describe", "pen"), ("style", "style"), ("select", "select"), ("format", "format"),
              ("erase", "erase"))
#: Styles offered by Style: key and the two colours of its swatch.
STYLES = (("watercolor", "#f2d9c4", "#b9d6e3"), ("comic", "#f2c94c", "#eb5757"),
          ("oil", "#7d5136", "#d9a066"), ("pencil", "#e6e6e6", "#8c8c8c"),
          ("neon", "#ff4ecd", "#3ae0ff"), ("pixel", "#4f8a55", "#8fd18f"),
          ("clay", "#e8a87c", "#b98b6e"), ("photo", "#56636e", "#c9d6df"))
MAX_TEXT = 4000
MAX_NOTE = 120
MAX_MESSAGE_BYTES = 16 * 1024 * 1024
BRUSH_SIZES = (6, 160)
CREDIT = frozenset({"insufficient_credit", "daily_cap", "no_active_plan", "payment_required"})
#: Kira Cloud's quota refusals: the month's quota is over, or its protection stopped today.
QUOTA = frozenset({"quota_exhausted", "quota_daily_protection"})
UNAVAILABLE = frozenset({"model_unavailable", "model_not_found"})
#: Refusals that another identical request cannot change.
FINAL = frozenset({"content_blocked", "INVALID_ARGUMENT", "INVALID_ATTACHMENT", "NOT_FOUND",
                   "UNSUPPORTED_IMAGES", "CONFLICT", "blocked"}) | CREDIT | QUOTA


def tool_label(tool: str) -> str:
    return {"describe": tr("Descrivi"), "style": tr("Stile"), "select": tr("Seleziona"),
            "format": tr("Formato"), "erase": tr("Cancella")}.get(tool, tool)


def style_label(key: str) -> str:
    return {"watercolor": tr("Acquerello"), "comic": tr("Fumetto"), "oil": tr("Pittura a olio"),
            "pencil": tr("Matita"), "neon": tr("Neon"), "pixel": tr("Pixel art"),
            "clay": tr("Argilla 3D"), "photo": tr("Foto realistica")}.get(key, "")


def style_phrase(key: str) -> str:
    """The style as the sentence names it: «in stile acquerello»."""
    return {"watercolor": tr("acquerello"), "comic": tr("fumetto"), "oil": tr("pittura a olio"),
            "pencil": tr("matita"), "neon": tr("neon"), "pixel": tr("pixel art"),
            "clay": tr("argilla 3D"), "photo": tr("foto realistica")}.get(key, "")


def _words(text: str) -> str:
    return " ".join(text.split())


def _clause(text: str) -> str:
    """The user's words inside a sentence: one line, without a closing full stop."""
    return _words(text).rstrip(" .;:,")


def edit_message(tool: str, text: str, *, style: str = "", keep: bool = True, ratio: str = "") -> str:
    """The message of an edit: the tool's name, then the fixed sentence with the user's words.

    The sentences are the ones the paid probe of the tools used; the tool's name in front
    tells whoever reads the chat which tool made the turn.
    """
    words = _clause(text)
    body: str
    if tool == "describe":
        body = tr("Modifica l'immagine allegata: {text}", text=words)
    elif tool == "style":
        name = style_phrase(style) or words
        body = (tr("Ridisegna l'immagine allegata in stile {style}, mantenendo la composizione.", style=name)
                if keep else tr("Ridisegna l'immagine allegata in stile {style}.", style=name))
        if style and words:
            extra = _words(text)
            body = body + " " + extra[:1].upper() + extra[1:]
    elif tool == "select":
        body = tr("Nella prima immagine cambia solo la zona evidenziata nella seconda: {text}. "
                  "Lascia tutto il resto com'è.", text=words)
    elif tool == "erase":
        body = (tr("Nella prima immagine togli ciò che è evidenziato nella seconda e ricostruisci lo sfondo: "
                   "{text}.", text=words) if words else
                tr("Nella prima immagine togli ciò che è evidenziato nella seconda e ricostruisci lo sfondo."))
    elif tool == "format":
        body = (tr("Allarga la scena al formato {ratio} riempiendo le zone vuote in modo coerente: {text}.",
                   ratio=ratio, text=words) if words else
                tr("Allarga la scena al formato {ratio} riempiendo le zone vuote in modo coerente.", ratio=ratio))
    else:
        return ""
    return f"{tool_label(tool)} — {body}"


def amount_text(value: float, currency: str) -> str:
    """Prices of pictures as the site and the model cards write them: three decimals below 0.10
    («0,055 €»), two from 0.10 up («0,18 €»). An amount that rounds up to 0.10 has two."""
    return money_text(value, currency, 3 if round(value, 3) < 0.1 else 2)


def _large(row: Json) -> bool:
    """A photo larger than what the model receives: it goes reduced, the answer at the model's size."""
    return model_scale(int(row.get("width") or 0), int(row.get("height") or 0)) < 1.0


def _ratio_of(width: int, height: int) -> float:
    return width / height if width > 0 and height > 0 else 1.0


def _dashes() -> QImage:
    """A 10-pixel checker: removing it from a line leaves every other 5-pixel square."""
    tile = QImage(10, 10, QImage.Format.Format_ARGB32_Premultiplied)
    tile.fill(Qt.GlobalColor.transparent)
    painter = QPainter(tile)
    painter.fillRect(0, 0, 5, 5, Qt.GlobalColor.black)
    painter.fillRect(5, 5, 5, 5, Qt.GlobalColor.black)
    painter.end()
    return tile


def _stripes(color: QColor) -> QImage:
    """A tile of 45-degree bands, strong and faint, that repeats without seams."""
    side, scale = 22, 4
    large = QImage(side * scale, side * scale, QImage.Format.Format_ARGB32_Premultiplied)
    large.fill(QColor(color.red(), color.green(), color.blue(), 51))
    painter = QPainter(large)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color.red(), color.green(), color.blue(), 140))
    full, half = side * scale, side * scale // 2
    for start in (-full, 0, full):
        painter.drawPolygon([QPointF(start, 0), QPointF(start + half, 0),
                             QPointF(start + half - full, full), QPointF(start - full, full)])
    painter.end()
    return large.scaled(side, side, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)


def selection_overlay(width: int, height: int, drawn: list[Json], scale: float, erase_look: bool,
                      fill: QColor, line: QColor) -> QImage:
    """The selection as the user sees it: a tinted zone (striped for Erase) with a dashed edge.

    The copy sent to the model is a different picture, made by the service (magenta).
    """
    scaled = [(item["mode"] == "erase", max(1.0, float(item["size"]) * scale),
               [(float(x) * scale, float(y) * scale) for x, y in item["points"]]) for item in drawn]
    mask = render_mask(width, height, scaled)
    if erase_look:
        # Diagonal bands of the danger colour, strong and faint, as in the examples.
        layer = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
        layer.fill(Qt.GlobalColor.transparent)
        painter = QPainter(layer)
        painter.fillRect(0, 0, width, height, QBrush(_stripes(fill)))
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        painter.drawImage(0, 0, mask)
        painter.end()
    else:
        layer = tinted(mask, QColor(fill.red(), fill.green(), fill.blue(), 97))
    # The edge: a two-pixel ring outside the zone, dashed.
    ring = dilate(mask, 2)
    painter = QPainter(ring)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
    painter.drawImage(0, 0, mask)
    painter.fillRect(0, 0, width, height, QBrush(_dashes()))
    painter.end()
    painter = QPainter(layer)
    painter.drawImage(0, 0, tinted(ring, line))
    painter.end()
    return layer


class ImageEditor(QObject):
    """The state of the editor page; QML only shows it and forwards what the user does."""

    changed = Signal()
    versionsChanged = Signal()
    selectionChanged = Signal()
    overlayChanged = Signal()

    def __init__(self, workspace: Workspace, parent: QObject | None = None) -> None:
        super().__init__(parent or workspace)
        self.workspace = workspace
        self.frames = BrowserFrameStore()
        self._open = False
        self._project_id = ""
        self._session_id = ""
        self._backend = ""
        self._versions: list[Json] = []
        self._root = ""
        self._selected = ""
        self._versions_error = ""
        self._compare = "after"
        self._tool = "describe"
        self._model = ""
        self._style = ""
        self._keep = True
        self._ratio = ""
        self._text = ""
        self._strokes: list[Json] = []
        self._brush = 40
        self._eraser = False
        self._references: list[Json] = []
        self._importing = 0
        self._prepared: dict[str, Json] = {}
        self._phase = ""          # "", "creating", "preparing", "configuring", "starting", "running"
        self._run_id = ""
        self._run_result: list[str] = []
        self._run_code = ""
        self._last: Json = {}
        self._error: Json = {}
        self._notice = ""
        self._versions_visible = True
        self._view: tuple[int, int, str, str, str] = (0, 0, "", "", "")
        self._overlay_key = ""
        self._overlay_revision = 0
        self._generation = 0
        workspace.changed.connect(self.changed)
        workspace.chatChanged.connect(self._chat_changed)
        workspace.eventApplied.connect(self._event)

    # ------------------------------------------------------------------ opening and closing
    @Slot("QVariantMap", result=bool)
    def canEdit(self, row: Json) -> bool:
        """A picture whose private copy Kira still holds can be edited, unless the editor made it.

        The mask, the highlighted copy, the canvas and the reduced copy of an edit show in its
        message only to say what the model received.
        """
        if not isinstance(row, dict) or not row.get("id"):
            return False
        made = row.get("edit")
        if isinstance(made, dict) and made.get("kind") in PREPARED_KINDS:
            return False
        return bool(self.workspace.imagePreview(row))

    @qt_property(bool, notify=changed)
    def chatEditable(self) -> bool:
        """The provider is the composer's until the chat has been saved."""
        return self._chat_backend() in IMAGE_PROVIDERS

    def _chat_backend(self) -> str:
        return str(self.workspace._session.get("backend") or self.workspace.backend)

    @qt_property(bool, notify=changed)
    def openaiApi(self) -> bool:
        return self._backend == "openai_api"

    def _quota_active(self) -> bool:
        return self._backend == "kira_cloud" and self.workspace.kiraCloudAccount.quotaActive

    @Slot("QVariantMap")
    def openPhoto(self, row: Json) -> None:
        """A photo of the user: in the composer, not sent yet, or in a message of this chat."""
        if isinstance(row, dict):
            self.openImage({**row, "origin": "photo"})

    @Slot("QVariantMap")
    def openImage(self, row: Json) -> None:
        if not self.chatEditable:
            return
        if not self.canEdit(row):
            self.workspace._problem(tr("L'immagine non è più disponibile su questo computer."))
            return
        self._generation += 1
        self._open = True
        self._backend = self._chat_backend()
        self._project_id = str(self.workspace.project.get("id", ""))
        self._session_id = self.workspace.sessionId
        draft = str(row.get("id") or "") in self.workspace.draft_image_ids()
        first = self._version_row({**row, "parent": "", "tool": "", "cost": {}, "model": "",
                                    "origin": "draft" if draft else str(row.get("origin") or "generated")})
        self._versions = [first]
        self._root = self._selected = first["id"]
        self._versions_error = ""
        self._compare = "after"
        self._model = ""
        self._tool = "describe"
        self._style = ""
        self._ratio = ""
        self._strokes = []
        self._text = ""
        self._references = []
        self._prepared = {}
        self._error = {}
        self._notice = ""
        self._phase = ""
        self._run_id = ""
        self._last = {}
        self._render_overlay()
        if self.providerOn and self.workspace.provider_catalog(self._backend) is None:
            self.workspace.discover(self._backend)
        self._load_versions(first["id"])
        self.versionsChanged.emit()
        self.selectionChanged.emit()
        self.changed.emit()

    @Slot()
    def close(self) -> None:
        if not self._open:
            return
        self._generation += 1
        self._open = False
        self._strokes = []
        self._run_id = ""
        self._phase = ""
        self._overlay_key = ""
        self.frames.clear()
        self.overlayChanged.emit()
        self.selectionChanged.emit()
        self.changed.emit()

    def _chat_changed(self) -> None:
        if self._phase == "creating":
            # The chat of the photo is being saved for its first edit: that is no reason to leave.
            return
        if self._open and (self.workspace.sessionId != self._session_id or self._chat_backend() != self._backend
                           or str(self.workspace.project.get("id", "")) != self._project_id):
            self.close()

    @qt_property(bool, notify=changed)
    def open(self) -> bool:
        return self._open

    @qt_property(bool, notify=selectionChanged)
    def hasUnsentSelection(self) -> bool:
        """Leaving now would lose a selection that was never sent."""
        return bool(self._strokes) and not self._phase

    # -------------------------------------------------------------------------- versions
    def _load_versions(self, image_id: str, select: str = "") -> None:
        if not self._session_id:
            # A photo of a new chat, not saved yet: its original is its only version.
            return
        generation = self._generation

        def received(result: Json) -> None:
            if generation != self._generation:
                return
            rows = result.get("versions") if isinstance(result, dict) else None
            if not isinstance(rows, list) or not rows:
                return
            self._versions = [self._version_row(row) for row in rows if isinstance(row, dict)]
            self._root = str(result.get("root") or self._versions[0]["id"])
            self._versions_error = ""
            known = {row["id"] for row in self._versions}
            wanted = select if select in known else self._selected if self._selected in known else \
                image_id if image_id in known else self._root
            self._select(wanted)
            self.versionsChanged.emit()
            self.changed.emit()

        def failed(error: Json) -> None:
            if generation != self._generation or error.get("code") == "DISCONNECTED":
                return
            self._versions_error = str(error.get("message") or tr("Versioni non disponibili"))
            self.changed.emit()

        self.workspace.client.request("image_edit.versions", {"session_id": self._session_id, "image_id": image_id},
                                      received, failed)

    @staticmethod
    def _version_row(row: Json) -> Json:
        cost = row.get("cost") if isinstance(row.get("cost"), dict) else {}
        return {"id": str(row.get("id", "")), "name": str(row.get("name") or ""), "mime": "image/png",
                "width": int(row.get("width") or 0), "height": int(row.get("height") or 0),
                "bytes": int(row.get("bytes") or 0), "sha256": str(row.get("sha256") or ""),
                "path": str(row.get("path") or ""), "parent": str(row.get("parent") or ""),
                "tool": str(row.get("tool") or ""), "note": str(row.get("note") or ""),
                "ratio": str(row.get("ratio") or ""), "outcome": str(row.get("outcome") or ""),
                "model": str(row.get("model") or ""), "run_id": str(row.get("run_id") or ""),
                # Before photos, every version came from an answer of the chat.
                "origin": str(row.get("origin") or "generated"), "cost": dict(cost or {})}

    def _version(self, identity: str) -> Json:
        return next((row for row in self._versions if row["id"] == identity), {})

    @qt_property("QVariantList", notify=versionsChanged)
    def versions(self) -> list[Json]:
        rows = []
        number = 0
        wanted = self._currency()
        for row in self._versions:
            original = row["id"] == self._root
            parts: list[str]
            if original:
                parts = [{"generated": tr("Originale · creata in chat"), "photo": tr("Originale · la tua foto"),
                          "draft": tr("Originale · la tua foto")}.get(row["origin"], tr("Originale"))]
            else:
                number += 1
                parts = [str(number), tool_label(row["tool"]) if row["tool"] else tr("Modifica")]
                share = row["cost"].get("quota")
                currency = wanted if row["cost"].get(wanted.lower()) is not None else next(
                    (name.upper() for name in ("eur", "usd") if row["cost"].get(name) is not None), "")
                if not self.openaiApi and isinstance(share, (int, float)) and not isinstance(share, bool):
                    # Counted by quota: the share the service reported for this edit, never an amount.
                    parts.append(tr("{share} della quota", share=share_text(float(share))))
                elif currency and not self._quota_active():
                    parts.append(amount_text(float(row["cost"][currency.lower()]), currency))
            rows.append({**row, "previewUrl": self.workspace.imagePreview(row), "original": original,
                         "number": number, "title": " · ".join(parts), "detail": row["note"],
                         "changedFraming": row["outcome"] == "model_image",
                         "selected": row["id"] == self._selected})
        return rows

    @Slot(str)
    def selectVersion(self, identity: str) -> None:
        if identity == self._selected or not self._version(identity) or self._phase:
            return
        self._select(identity)
        self.versionsChanged.emit()
        self.changed.emit()

    def _select(self, identity: str) -> None:
        if identity != self._selected:
            self._strokes = []
            self._prepared = {}
            self._selected = identity
            self._render_overlay()
            self.selectionChanged.emit()
        self._compare = "after"
        if self._ratio and self._same_ratio(self._ratio, self._version(identity)):
            self._ratio = ""

    @qt_property("QVariantMap", notify=changed)
    def image(self) -> Json:
        """The version on screen: the chosen one, or the one it came from while comparing."""
        row = self._version(self._selected)
        if self.compare == "before":
            row = self._version(row["parent"]) or row
        return {**row, "previewUrl": self.workspace.imagePreview(row)} if row else {}

    @qt_property("QVariantMap", notify=changed)
    def source(self) -> Json:
        """The version the next edit starts from."""
        row = self._version(self._selected)
        return {**row, "previewUrl": self.workspace.imagePreview(row)} if row else {}

    @qt_property(bool, notify=changed)
    def canCompare(self) -> bool:
        return bool(self._version(self._version(self._selected).get("parent", "")))

    @qt_property(str, notify=changed)
    def compare(self) -> str:
        return self._compare if self.canCompare else "after"

    @Slot(str)
    def setCompare(self, value: str) -> None:
        if value in {"before", "after"} and (value == "after" or self.canCompare) and value != self._compare:
            self._compare = value
            self.changed.emit()

    @qt_property(bool, notify=changed)
    def versionsVisible(self) -> bool:
        return self._versions_visible

    @Slot(bool)
    def setVersionsVisible(self, visible: bool) -> None:
        if visible != self._versions_visible:
            self._versions_visible = visible
            self.changed.emit()

    @qt_property(str, notify=changed)
    def versionsError(self) -> str:
        return self._versions_error

    @qt_property(str, notify=changed)
    def changedFramingNotice(self) -> str:
        return tr("Il modello ha cambiato anche il resto: ho tenuto la sua immagine") \
            if self._version(self._selected).get("outcome") == "model_image" else ""

    # ----------------------------------------------------------------------------- models
    def _catalog_rows(self) -> list[Json]:
        catalog = self.workspace.provider_catalog(self._backend) if self.providerOn else None
        rows = catalog.get("models") if isinstance(catalog, dict) else None
        return [row for row in rows if isinstance(row, dict) and isinstance(row.get("id"), str)
                and isinstance(row.get("capabilities"), dict)
                and row["capabilities"].get("image_generation") is True] if isinstance(rows, list) else []

    @staticmethod
    def _tools_of(row: Json) -> list[str]:
        if not row:
            return []
        capabilities = row.get("capabilities") or {}
        return available_tools(row.get("image_edit_tools"), vision=capabilities.get("images") is True,
                               limit=row.get("max_reference_images"))

    def _current(self) -> str:
        """The chosen model, else the one that made the picture if it can edit, else Nano Banana 3."""
        rows = self._catalog_rows()
        if any(row["id"] == self._model for row in rows):
            return self._model
        made_by = self._version(self._selected).get("model") or self._version(self._root).get("model") or ""
        preferred = self.workspace.selectedModel if self.openaiApi else PREFERRED_MODEL
        for candidate in (made_by, preferred):
            row = next((item for item in rows if item["id"] == candidate), None)
            if row is not None and self._tools_of(row):
                return str(candidate)
        editing = next((str(row["id"]) for row in rows if self._tools_of(row)), "")
        return editing or (str(rows[0]["id"]) if rows else "")

    def _row(self, model: str | None = None) -> Json:
        wanted = self._current() if model is None else model
        return next((row for row in self._catalog_rows() if row["id"] == wanted), {})

    def _tools(self) -> list[str]:
        return self._tools_of(self._row())

    @qt_property("QVariantList", notify=changed)
    def models(self) -> list[Json]:
        return [{"id": row["id"], "name": str(row.get("name") or row["id"]),
                 "retention": model_catalog.retention(row),
                 "canEdit": bool(self._tools_of(row))} for row in self._catalog_rows()]

    @qt_property(str, notify=changed)
    def model(self) -> str:
        return self._current()

    @qt_property(str, notify=changed)
    def modelName(self) -> str:
        row = self._row()
        return str(row.get("name") or row.get("id") or "")

    @qt_property("QVariantMap", notify=changed)
    def retention(self) -> Json:
        """The chosen model's data retention, shown by RetentionLabel.qml in the top bar."""
        return model_catalog.retention(self._row())

    @Slot(str)
    def setModel(self, model: str) -> None:
        if model == self._current() or not self._row(model) or self._phase:
            return
        self._model = model
        self._error = {}
        self._notice = ""
        if self._tool not in self._tools() and self._tools():
            self._use_tool(self._tools()[0])
        room = max(0, self._reference_limit() - self._editor_images())
        if len(self._references) > room:
            self._references = self._references[:room]
            self._notice = tr("Con questo modello restano {count} immagini di riferimento.", count=room)
        self.changed.emit()

    # ------------------------------------------------------------------------------ tools
    def _reason(self, tool: str, row: Json) -> str:
        if not row:
            return tr("Scegli un modello di immagini OpenAI API") if self.openaiApi else tr("Scegli un modello di Kira Cloud")
        listed = isinstance(row.get("image_edit_tools"), list)
        limit = reference_limit(row.get("max_reference_images"), listed=listed)
        if (row.get("capabilities") or {}).get("images") is not True or limit < 1:
            return tr("Questo modello non accetta immagini")
        if limit < MIN_REFERENCES[tool]:
            return tr("Questo modello accetta una sola immagine")
        return tr("Non ancora provato con questo modello")

    @qt_property("QVariantList", notify=changed)
    def tools(self) -> list[Json]:
        row = self._row()
        allowed = self._tools_of(row)
        return [{"id": tool, "label": tool_label(tool), "icon": icon, "enabled": tool in allowed,
                 "reason": "" if tool in allowed else self._reason(tool, row), "selected": tool == self._tool}
                for tool, icon in TOOL_ICONS]

    @qt_property(str, notify=changed)
    def tool(self) -> str:
        return self._tool

    @Slot(str)
    def selectTool(self, tool: str) -> None:
        if tool not in TOOLS or self._phase:
            return
        if tool not in self._tools():
            self._notice = tool_label(tool) + ": " + self._reason(tool, self._row())
            self.changed.emit()
            return
        if tool != self._tool:
            self._use_tool(tool)
        self._notice = ""
        self._error = {}
        self.changed.emit()

    def _use_tool(self, tool: str) -> None:
        self._tool = tool
        if tool not in MASK_TOOLS and self._strokes:
            self._strokes = []
            self._prepared = {}
            self.selectionChanged.emit()
        self._render_overlay()

    @qt_property("QVariantList", notify=changed)
    def styles(self) -> list[Json]:
        return [{"id": key, "label": style_label(key), "from": first, "to": second, "selected": key == self._style}
                for key, first, second in STYLES]

    @qt_property(str, notify=changed)
    def style(self) -> str:
        return self._style

    @Slot(str)
    def setStyle(self, key: str) -> None:
        if key and not style_label(key):
            return
        self._style = "" if key == self._style else key
        self.changed.emit()

    @qt_property(bool, notify=changed)
    def keepComposition(self) -> bool:
        return self._keep

    @Slot(bool)
    def setKeepComposition(self, keep: bool) -> None:
        if keep != self._keep:
            self._keep = keep
            self.changed.emit()

    @staticmethod
    def _same_ratio(ratio: str, row: Json) -> bool:
        width, height = int(row.get("width") or 0), int(row.get("height") or 0)
        return bool(width and height) and abs(ratio_value(ratio) / _ratio_of(width, height) - 1) <= RATIO_TOLERANCE

    @qt_property("QVariantList", notify=changed)
    def formats(self) -> list[Json]:
        source = self._version(self._selected)
        return [{"id": ratio, "enabled": not self._same_ratio(ratio, source),
                 "reason": tr("È già il formato dell'immagine") if self._same_ratio(ratio, source) else "",
                 "selected": ratio == self._ratio} for ratio in FORMATS]

    @qt_property(str, notify=changed)
    def ratio(self) -> str:
        return self._ratio

    @Slot(str)
    def setRatio(self, ratio: str) -> None:
        if ratio in FORMATS and ratio != self._ratio and not self._same_ratio(ratio, self._version(self._selected)):
            self._ratio = ratio
            self.changed.emit()

    @qt_property("QVariantMap", notify=changed)
    def formatPreview(self) -> Json:
        """Where the source sits in the enlarged canvas, as fractions of the canvas."""
        source = self._version(self._selected)
        width, height = int(source.get("width") or 0), int(source.get("height") or 0)
        if self._tool != "format" or not self._ratio or not width or not height:
            return {}
        target, current = ratio_value(self._ratio), _ratio_of(width, height)
        sides = target > current
        canvas_width, canvas_height = (height * target, float(height)) if sides else (float(width), width / target)
        return {"ratio": canvas_width / canvas_height, "x": (canvas_width - width) / 2 / canvas_width,
                "y": (canvas_height - height) / 2 / canvas_height, "width": width / canvas_width,
                "height": height / canvas_height, "sides": sides}

    # ------------------------------------------------------------------------ the selection
    @qt_property(int, notify=changed)
    def brushSize(self) -> int:
        return self._brush

    @Slot(int)
    def setBrushSize(self, size: int) -> None:
        size = max(BRUSH_SIZES[0], min(BRUSH_SIZES[1], int(size)))
        if size != self._brush:
            self._brush = size
            self.changed.emit()

    @qt_property(bool, notify=changed)
    def eraser(self) -> bool:
        return self._eraser

    @Slot(bool)
    def setEraser(self, eraser: bool) -> None:
        if eraser != self._eraser:
            self._eraser = eraser
            self.changed.emit()

    @qt_property(bool, notify=selectionChanged)
    def hasSelection(self) -> bool:
        return any(stroke["mode"] == "paint" for stroke in self._strokes)

    @qt_property(int, notify=selectionChanged)
    def strokeCount(self) -> int:
        return len(self._strokes)

    @qt_property("QVariantList", notify=selectionChanged)
    def strokes(self) -> list[Json]:
        """The selection in the picture's own pixels (what the service turns into a mask)."""
        return [dict(stroke) for stroke in self._strokes]

    @Slot("QVariantList", float, float, result=bool)
    def addStroke(self, points: list[Any], size: float, scale: float) -> bool:
        """A stroke drawn on screen: points and size in screen pixels, ``scale`` screen pixels per picture pixel."""
        source = self._version(self._selected)
        if (self._tool not in MASK_TOOLS or not source or self._phase or not isinstance(points, list)
                or not isinstance(scale, (int, float)) or scale <= 0):
            return False
        if len(self._strokes) >= MAX_STROKES:
            self._notice = tr("La selezione ha già troppi tratti: annulla l'ultimo o ricomincia la selezione.")
            self.changed.emit()
            return False
        stroke: Json = {"mode": "erase" if self._eraser else "paint",
                        "size": round(max(1.0, float(size) / scale), 2),
                        "points": [[round(float(point[0]) / scale, 1), round(float(point[1]) / scale, 1)]
                                   for point in points[:2000]
                                   if isinstance(point, (list, tuple)) and len(point) == 2
                                   and all(isinstance(value, (int, float)) for value in point)]}
        used = sum(len(item["points"]) for item in self._strokes)
        if not stroke["points"] or used + len(stroke["points"]) > MAX_POINTS:
            return False
        try:
            checked_strokes([*self._strokes, stroke], int(source["width"]), int(source["height"]))
        except Exception:
            return False
        self._strokes.append(stroke)
        self._prepared = {}
        self._notice = ""
        self._render_overlay()
        self.selectionChanged.emit()
        self.changed.emit()
        return True

    @Slot()
    def undoStroke(self) -> None:
        if self._strokes and not self._phase:
            self._strokes.pop()
            self._prepared = {}
            self._render_overlay()
            self.selectionChanged.emit()
            self.changed.emit()

    @Slot()
    def clearSelection(self) -> None:
        if self._strokes and not self._phase:
            self._strokes = []
            self._prepared = {}
            self._render_overlay()
            self.selectionChanged.emit()
            self.changed.emit()

    @Slot(int, int, str, str, str)
    def setView(self, width: int, height: int, fill: str, line: str, erase: str) -> None:
        """The size the picture is shown at, and the theme's colours for the selection."""
        view = (max(0, int(width)), max(0, int(height)), str(fill), str(line), str(erase))
        if view != self._view:
            self._view = view
            self._render_overlay()

    @qt_property(str, notify=overlayChanged)
    def overlayUrl(self) -> str:
        return f"image://kira-image-editor/{self._overlay_key}" if self._overlay_key else ""

    def _render_overlay(self) -> None:
        width, height, fill, line, erase = self._view
        source = self._version(self._selected)
        if not self._strokes or width < 2 or height < 2 or not source.get("width") or self._tool not in MASK_TOOLS:
            if self._overlay_key:
                self._overlay_key = ""
                self.frames.clear()
                self.overlayChanged.emit()
            return
        erasing = self._tool == "erase"
        image = selection_overlay(width, height, self._strokes, width / int(source["width"]), erasing,
                                  QColor(erase or "#f09595") if erasing else QColor(fill or "#e0a06a"),
                                  QColor(erase or "#f09595") if erasing else QColor(line or "#f3c595"))
        self._overlay_revision += 1
        self._overlay_key = f"selection-{self._overlay_revision}"
        self.frames.publish(self._overlay_key, image)
        self.overlayChanged.emit()

    # ------------------------------------------------------------------------ references
    def _editor_images(self) -> int:
        return MIN_REFERENCES.get(self._tool, 1)

    def _reference_limit(self) -> int:
        row = self._row()
        return min(MAX_IMAGES, reference_limit(row.get("max_reference_images"),
                                               listed=isinstance(row.get("image_edit_tools"), list))) if row else 0

    def _edit_sizes(self) -> list[int]:
        """About what the edit's own pictures weigh: the source (a large photo goes reduced, about
        its share of pixels at the model's size), and its highlighted copy for a selection."""
        source = self._version(self._selected)
        share = model_scale(int(source.get("width") or 0), int(source.get("height") or 0)) ** 2
        return [int(int(source.get("bytes") or 0) * share)] * (2 if self._tool in MASK_TOOLS else 1)

    @qt_property(int, notify=changed)
    def referenceRoom(self) -> int:
        """Reference pictures the user may still add: the model's limit, within four per message."""
        return max(0, self._reference_limit() - self._editor_images() - len(self._references) - self._importing)

    @qt_property("QVariantList", notify=changed)
    def references(self) -> list[Json]:
        return [{**row, "preview_url": self.workspace.imagePreview(row)} for row in self._references]

    @Slot("QVariantList")
    def addReferences(self, urls: list[Any]) -> None:
        paths = [QUrl(str(url)).toLocalFile() if str(url).startswith("file:") else str(url) for url in urls]
        paths = [path for path in paths if path]
        room = self.referenceRoom
        if len(paths) > room:
            self._notice = (tr("Con questo modello e questo strumento puoi aggiungere ancora {count} immagini "
                               "di riferimento.", count=room) if room != 1 else
                            tr("Con questo modello e questo strumento puoi aggiungere ancora 1 immagine "
                               "di riferimento."))
            paths = paths[:room]
        generation = self._generation
        # Each reference is reduced only as much as the edit's 16 MiB require, leaving room
        # for the others: the editor's own pictures first, then the references already there.
        sizes = [*self._edit_sizes(), *(int(row.get("bytes") or 0) for row in self._references)]
        for path in paths:
            target = image_byte_target(sizes)
            if not target:
                self._notice = tr("Le immagini di questa modifica superano 16 MiB: togli qualche riferimento.")
                break
            sizes.append(target)
            self._importing += 1

            def received(result: Json, generation: int = generation) -> None:
                self._importing = max(0, self._importing - 1)
                row = result.get("attachment") if isinstance(result, dict) else None
                if (generation == self._generation and isinstance(row, dict) and self.workspace.imagePreview(row)
                        and not any(item["id"] == row.get("id") for item in self._references)
                        and self.referenceRoom > 0):
                    self._references.append({key: row.get(key) for key in
                                             ("id", "name", "mime", "width", "height", "bytes", "sha256")})
                self.changed.emit()

            def failed(error: Json, generation: int = generation) -> None:
                self._importing = max(0, self._importing - 1)
                if generation == self._generation:
                    self._notice = attachment_error_text(error)
                self.changed.emit()

            self.workspace.client.request("attachment.import", {"path": path, "max_bytes": target}, received,
                                          failed)
        self.changed.emit()

    @Slot(str)
    def removeReference(self, identity: str) -> None:
        remaining = [row for row in self._references if row["id"] != identity]
        if len(remaining) != len(self._references):
            self._references = remaining
            self.changed.emit()

    # ------------------------------------------------------------------------ text and help
    @qt_property(str, notify=changed)
    def text(self) -> str:
        return self._text

    @Slot(str)
    def setText(self, text: str) -> None:
        text = text[:MAX_TEXT]
        if text != self._text:
            self._text = text
            self.changed.emit()

    @qt_property(str, notify=changed)
    def placeholder(self) -> str:
        if self._tool == "describe":
            return tr("Descrivi la modifica, per esempio: fai il laptop di vetro trasparente")
        if self._tool == "style":
            return tr("Uno stile tuo, o un dettaglio per quello scelto (per esempio: colori caldi)")
        if self._tool == "select":
            return tr("Cosa mettere nella zona colorata? Per esempio: un laptop di vetro trasparente")
        if self._tool == "erase":
            return tr("Cosa togliere? (facoltativo)")
        preview = self.formatPreview
        return tr("Cosa mettere sopra e sotto? (facoltativo)") if preview and not preview.get("sides") \
            else tr("Cosa mettere ai lati? (facoltativo)")

    @qt_property(str, notify=changed)
    def hint(self) -> str:
        """What to do with the tool, at the right of its options."""
        if self._tool == "describe":
            return tr("Scrivi cosa cambiare: il modello rifà l'immagine partendo da questa.")
        if self._tool == "style":
            return tr("Scegli uno stile o scrivilo tu.")
        if self._tool == "select":
            return tr("Colora la zona da cambiare: il resto dell'immagine non si tocca.")
        if self._tool == "erase":
            return tr("Passa il pennello su ciò che vuoi togliere.")
        if not self._ratio:
            return tr("Scegli il formato nuovo: il modello allarga la scena.")
        source = self._version(self._selected)
        current = next((ratio for ratio in FORMATS if self._same_ratio(ratio, source)), "")
        if current:
            return tr("Da {old} a {new}: il modello allarga la scena.", old=current, new=self._ratio)
        return tr("Da {width} × {height} a {new}: il modello allarga la scena.",
                  width=int(source.get("width") or 0), height=int(source.get("height") or 0), new=self._ratio)

    @qt_property(str, notify=changed)
    def help(self) -> str:
        """The line under the field: what happens to the picture, with an example."""
        if self._tool == "describe":
            return tr("Per esempio «metti un gatto sulla sedia» o «rendi la scena notturna». Ogni modifica è "
                      "una versione nuova e l'originale non si perde.")
        if self._tool == "style":
            return tr("Lo stile vale per tutta l'immagine. Per cambiare solo una parte usa Seleziona.")
        if self._tool == "select":
            return tr("Il resto resta com'era: Kira rimette i pixel originali fuori dalla zona. Ogni modifica "
                      "è una versione nuova e l'originale non si perde.")
        if self._tool == "erase":
            return tr("Se non scrivi niente, Kira chiede di togliere ciò che hai segnato e di ricostruire lo sfondo.")
        return tr("Se non scrivi niente, il modello continua la scena in modo naturale.")

    @qt_property(str, notify=changed)
    def sizeNotice(self) -> str:
        """One line when the photo is much larger than what the model returns (about 1K)."""
        source = self._version(self._selected)
        if not _large(source):
            return ""
        size = {"width": int(source["width"]), "height": int(source["height"])}
        if self._tool in MASK_TOOLS:
            return tr("Foto grande ({width} × {height}): il resto resta a piena risoluzione, solo la zona "
                      "cambiata avrà la risoluzione del modello.", **size)
        return tr("Foto grande ({width} × {height}): l'immagine nuova avrà la risoluzione del modello, "
                  "più bassa.", **size)

    # ---------------------------------------------------------------------------- price
    def _currency(self) -> str:
        pricing = self._row().get("pricing")
        return "USD" if isinstance(pricing, dict) and pricing.get("currency") == "USD" else "EUR"

    def _estimate(self) -> float | None:
        pricing = self._row().get("pricing")
        if not isinstance(pricing, dict):
            return None
        return price_estimate(pricing.get("per_image"), pricing.get("per_reference_image"),
                              self._editor_images() + len(self._references))

    def _quota_share(self) -> float | None:
        """Counted by quota: about how much of the month one edit uses, from the catalog's estimate
        of pictures per month; the pictures sent with it weigh as their price does."""
        if not self._quota_active():
            return None
        row = self._row()
        usage = row.get("usage_estimate")
        pictures = usage.get("month_images") if isinstance(usage, dict) else None
        if isinstance(pictures, bool) or not isinstance(pictures, (int, float)) or pictures <= 0:
            return None
        pricing = row.get("pricing")
        per_image = pricing.get("per_image") if isinstance(pricing, dict) else None
        estimate = self._estimate()
        weight = (estimate / per_image if estimate is not None and isinstance(per_image, (int, float))
                  and not isinstance(per_image, bool) and per_image > 0 else 1.0)
        return 100.0 / pictures * max(1.0, weight)

    @qt_property(str, notify=changed)
    def priceText(self) -> str:
        if self.openaiApi:
            return ""
        if self._quota_active():
            # Counted by quota: a share of the month, never an amount.
            share = self._quota_share()
            return tr("circa {share} della quota", share=share_text(share)) if share is not None else ""
        estimate = self._estimate()
        return tr("circa {amount}", amount=amount_text(estimate, self._currency())) if estimate is not None else ""

    @qt_property(str, notify=changed)
    def submitText(self) -> str:
        price = self.priceText
        return tr("Modifica · {price}", price=price) if price else tr("Modifica")

    # --------------------------------------------------------------------- can it be sent
    @qt_property(bool, notify=changed)
    def providerOn(self) -> bool:
        return self._backend in IMAGE_PROVIDERS and self.workspace.isProviderEnabled(self._backend)

    @Slot()
    def turnOnProvider(self) -> None:
        """Enable only the provider the user saw when the editor opened."""
        backend = self._backend
        if not self._open or backend != self._chat_backend():
            return

        def then() -> None:
            if self.workspace.provider_catalog(backend) is None:
                self.workspace.discover(backend)
            self.changed.emit()

        self.workspace.turn_on_then(backend, then)

    @qt_property(str, notify=changed)
    def blocker(self) -> str:
        """Why no edit can be sent now (the page says it; empty when one can)."""
        if not self._open:
            return ""
        if self._backend != self._chat_backend():
            return tr("Il provider della chat è cambiato. Riapri l’editor.")
        if not self.providerOn:
            return tr("OpenAI API è disattivato") if self.openaiApi else tr("Kira Cloud è spento")
        catalog = self.workspace.provider_catalog(self._backend)
        if self.openaiApi:
            if catalog is None:
                return tr("Rilevamento del provider…")
            if not self._catalog_rows() or not catalog.get("available"):
                return str(catalog.get("error") or tr("Nessun modello di immagini disponibile per questa chiave OpenAI."))
        if catalog is None:
            return tr("Leggo i modelli di Kira Cloud…")
        if isinstance(catalog, dict) and catalog.get("available") is False:
            return str(catalog.get("error") or tr("I modelli di Kira Cloud non sono disponibili in questo momento."))
        if not self._catalog_rows():
            return tr("Nessun modello di Kira Cloud crea immagini in questo momento.")
        if not self._tools():
            return tr("{model} non modifica immagini: scegli un altro modello.", model=self.modelName)
        if self._tool not in self._tools():
            return tool_label(self._tool) + ": " + self._reason(self._tool, self._row())
        return ""

    def _missing(self) -> str:
        """What the user still has to do before sending."""
        words = _words(self._text)
        if self._tool == "describe" and not words:
            return tr("Scrivi cosa cambiare.")
        if self._tool == "style" and not self._style and not words:
            return tr("Scegli uno stile o scrivilo tu.")
        if self._tool == "select" and not self.hasSelection:
            return tr("Colora con il pennello la zona da cambiare.")
        if self._tool == "erase" and not self.hasSelection:
            return tr("Passa il pennello su ciò che vuoi togliere.")
        if self._tool == "select" and not words:
            return tr("Scrivi cosa mettere nella zona colorata.")
        if self._tool == "format" and not self._ratio:
            return tr("Scegli il formato nuovo.")
        if self._importing:
            return tr("Aspetta che le immagini di riferimento siano pronte.")
        size = sum(self._edit_sizes()) + sum(int(row.get("bytes") or 0) for row in self._references)
        if size > MAX_MESSAGE_BYTES:
            return tr("Le immagini di questa modifica superano 16 MiB: togli qualche riferimento.")
        return ""

    @qt_property(bool, notify=changed)
    def busy(self) -> bool:
        return bool(self._phase)

    @qt_property(bool, notify=changed)
    def running(self) -> bool:
        return self._phase == "running"

    @qt_property(bool, notify=changed)
    def canSubmit(self) -> bool:
        return (self._open and not self._phase and not self.blocker and not self._missing()
                and not self.workspace.busy)

    @qt_property(str, notify=changed)
    def waitingFor(self) -> str:
        """The muted reason next to a disabled Edit button."""
        if self._phase or self.blocker:
            return ""
        if self.workspace.busy:
            return tr("Kira sta lavorando in questa chat: aspetta che finisca.")
        return self._missing()

    @qt_property(str, notify=changed)
    def status(self) -> str:
        model = str(self._last.get("name") or self.modelName)
        return {"creating": tr("Creo la chat della foto…"),
                "preparing": tr("Preparo le immagini della modifica…"),
                "configuring": tr("Scelgo {model} per questa chat…", model=model),
                "starting": tr("Invio la modifica…"),
                "running": tr("{model} sta modificando l'immagine…", model=model)}.get(self._phase, "")

    @qt_property("QVariantMap", notify=changed)
    def error(self) -> Json:
        return dict(self._error)

    @qt_property(str, notify=changed)
    def notice(self) -> str:
        return self._notice

    @Slot()
    def dismissError(self) -> None:
        if self._error or self._notice:
            self._error = {}
            self._notice = ""
            self.changed.emit()

    # ------------------------------------------------------------------------- sending
    def _key(self) -> str:
        identity = {"source": self._selected, "tool": self._tool,
                    "ratio": self._ratio if self._tool == "format" else "",
                    "strokes": self._strokes if self._tool in MASK_TOOLS else []}
        return hashlib.sha256(json.dumps(identity, sort_keys=True).encode("utf-8")).hexdigest()

    def _note(self) -> str:
        words = _words(self._text)
        if self._tool == "style" and self._style:
            words = str(style_label(self._style)) + (" · " + words if words else "")
        return words[:MAX_NOTE]

    @Slot()
    def submit(self) -> None:
        if not self.canSubmit:
            reason = self.blocker or self.waitingFor
            if reason and not self._phase:
                self._notice = reason
                self.changed.emit()
            return
        if not self._session_id:
            self._create_chat()
            return
        source = self._version(self._selected)
        prompt = str(edit_message(self._tool, self._text, style=self._style, keep=self._keep, ratio=self._ratio))
        extras = [str(row["id"]) for row in self._references]
        self._error = {}
        self._notice = ""
        generation = self._generation
        model: Json = {"id": self._current(), "name": self.modelName, "price": self.priceText}
        if self._tool not in RECOMPOSED_TOOLS and not _large(source):
            self._send(prompt, [source["id"], *extras], {"tool": self._tool, "source": source["id"]}, model,
                       generation)
            return
        key = self._key()
        if key in self._prepared:
            self._send_prepared(prompt, self._prepared[key], extras, model, generation)
            return
        params: Json = {"session_id": self._session_id, "source": source["id"], "tool": self._tool}
        if self._tool in MASK_TOOLS:
            params["strokes"] = [dict(stroke) for stroke in self._strokes]
        elif self._tool == "format":
            params["ratio"] = self._ratio
        self._phase = "preparing"
        self.selectionChanged.emit()
        self.changed.emit()

        def received(result: Json) -> None:
            if generation != self._generation:
                return
            self._phase = ""
            if not isinstance(result, dict) or not isinstance(result.get("image_edit"), dict):
                self._fail({"message": tr("La modifica non è stata preparata.")})
                return
            self._prepared = {key: result}
            self._send_prepared(prompt, result, extras, model, generation)

        def failed(error: Json) -> None:
            if generation != self._generation:
                return
            self._phase = ""
            self.selectionChanged.emit()
            self._fail(error)

        self.workspace.client.request("image_edit.prepare", params, received, failed)

    def _create_chat(self) -> None:
        """The first edit of a photo in a new chat saves the chat, once, as a first message does.

        The editor's model becomes the chat's; the edit then goes as usual. If the chat is not
        saved nothing starts and the photo stays in the text field.
        """
        generation = self._generation
        project = self._project_id
        model = self._current()
        if self.workspace.selectedModel != model:
            self.workspace.setModel(model)

        def created() -> None:
            if generation != self._generation:
                return
            self._phase = ""
            self._session_id = self.workspace.sessionId
            self.submit()

        def failed(error: Json) -> None:
            if generation != self._generation:
                return
            self._phase = ""
            self.selectionChanged.emit()
            if self.workspace.sessionId or str(self.workspace.project.get("id", "")) != project:
                self.close()  # another chat was opened meanwhile
                return
            detail = _words(str(error.get("message") or ""))
            text = tr("La chat non è stata creata, quindi la modifica non è partita e non costa niente: "
                      "la foto resta nel campo di testo. Riprova tra poco.")
            self._fail({"code": "chat_not_created", "message": text + (" (" + detail + ")" if detail else "")})

        self._error = {}
        self._notice = ""
        self._phase = "creating"
        self.selectionChanged.emit()
        self.changed.emit()
        if not self.workspace.create_chat(created, failed):
            self._phase = ""
            self.selectionChanged.emit()
            self._fail({"code": "chat_not_created", "message": tr(
                "Kira non può creare la chat adesso: la modifica non è partita e la foto resta nel campo di testo.")})

    def _send_prepared(self, prompt: str, prepared: Json, extras: list[str], model: Json, generation: int) -> None:
        descriptor = dict(prepared["image_edit"])
        # The service lists what it prepared in the order the model receives it; the source
        # goes first unless a reduced copy or a canvas stands for it.
        made = [str(row["id"]) for row in prepared.get("attachments", []) if isinstance(row, dict)]
        stands_in = "reduced" in descriptor or descriptor.get("tool") == "format"
        attachments = made if stands_in else [str(descriptor["source"]), *made]
        self._send(prompt, [*attachments, *extras], descriptor, model, generation)

    def _send(self, prompt: str, attachments: list[str], descriptor: Json, model: Json, generation: int) -> None:
        note = self._note()
        if note:
            descriptor = {**descriptor, "note": note}
        self._last = {"prompt": prompt, "attachments": attachments, "image_edit": descriptor, **model}
        self._start(generation)

    def _start(self, generation: int) -> None:
        last = self._last
        chat = (self._project_id, self._session_id)

        def go() -> None:
            if generation != self._generation:
                return
            if (self._backend != self._chat_backend() or not self.providerOn
                    or self.workspace.selectedModel != last["id"]):
                self.close()
                return
            self._phase = "starting"
            self.changed.emit()
            reason = self.workspace.start_image_edit(last["prompt"], last["attachments"], last["image_edit"],
                                                     started, unsent)
            if reason:
                self._phase = ""
                self.selectionChanged.emit()
                self._fail({"code": "blocked", "message": reason})

        def started(run: Json) -> None:
            source = str(last["image_edit"].get("source") or "")
            if any(row.get("id") == source for row in self.workspace._draft_images.get(chat, [])):
                # The photo of the composer went with its first edit: it does not leave twice,
                # even when the editor was closed meanwhile.
                self.workspace.acknowledge_images(chat[0], chat[1], [source])
            if generation != self._generation:
                return
            self._phase = "running"
            self._run_id = str(run.get("id", ""))
            self._run_result = []
            self._run_code = ""
            self.changed.emit()

        def refused(error: Json) -> None:
            if generation != self._generation:
                return
            self._phase = ""
            self.selectionChanged.emit()
            self._fail(error)

        def unsent(error: Json) -> None:
            # Without the service the chat keeps the start and sends it again once it is back.
            if error.get("code") != "DISCONNECTED":
                refused(error)

        self._phase = "starting"
        self.selectionChanged.emit()
        if self.workspace.selectedModel != last["id"]:
            # The edit's model becomes the chat's model, as when it is chosen in the chat.
            self._phase = "configuring"
            self.changed.emit()
            if not self.workspace._configure_session(last["id"], "", then=go, otherwise=refused):
                self._phase = ""
                self.selectionChanged.emit()
                self._fail({"code": "blocked", "message": tr("Il modello della chat non si può cambiare adesso.")})
            return
        go()

    def _fail(self, error: Json, *, code: str = "") -> None:
        code = code or str(error.get("code") or "")
        message = _words(str(error.get("message") or ""))[:400]
        model = str(self._last.get("name") or self.modelName)
        text: str
        if code == "content_blocked":
            text = tr("Il modello ha rifiutato questa modifica per le sue regole sui contenuti. "
                      "Prova a descriverla in un altro modo.")
        elif self.openaiApi:
            text = tr("La modifica non è riuscita.")
        elif code == "image_failed":
            text = tr("Il modello non ha consegnato l'immagine e non è stato addebitato niente. "
                      "Kira non riprova da sola.")
        elif code == "quota_exhausted":
            text = tr("La quota del mese di Kira Cloud è finita: le modifiche riprendono con il rinnovo della quota.")
        elif code == "quota_daily_protection":
            text = tr("Oggi la protezione della quota ha fermato Kira Cloud: le modifiche riprendono domani. "
                      "La protezione si disattiva dalla Console.")
        elif code in CREDIT:
            text = tr("Il credito di Kira Cloud non basta per questa modifica. Ricaricalo dalla Console "
                      "di Kira Cloud, poi riprova.")
        elif code in UNAVAILABLE:
            text = tr("{model} non è disponibile in questo momento. Scegli un altro modello o riprova più tardi.",
                      model=model)
        else:
            text = message or tr("La modifica non è riuscita.")
        price = str(self._last.get("price") or "")
        self._error = {"code": code, "text": text, "retry": bool(self._last) and code not in FINAL,
                       "retryText": tr("Riprova · {price}", price=price) if price else tr("Riprova"),
                       "retryNote": tr("Ogni tentativo è una richiesta nuova e usa di nuovo la quota.")
                       if self._quota_active()
                       else tr("Ogni tentativo è una richiesta nuova e si paga di nuovo.")}
        self.changed.emit()

    @Slot()
    def retry(self) -> None:
        """The user asks again, knowing it is a new request that is paid again."""
        if not self._last or self._phase or not self._open or self.blocker or self.workspace.busy:
            return
        self._error = {}
        self._start(self._generation)

    @Slot()
    def stop(self) -> None:
        if self._phase == "running":
            self.workspace.stop()

    def _event(self, event: Json) -> None:
        if not self._run_id or event.get("run_id") != self._run_id:
            return
        kind = event.get("type")
        given = event.get("payload")
        payload: Json = given if isinstance(given, dict) else {}
        if kind == "tool.completed" and payload.get("name") == f"{self._backend}.image_generation":
            answered = payload.get("result")
            result: Json = answered if isinstance(answered, dict) else {}
            reported = result.get("error")
            failure: Json = reported if isinstance(reported, dict) else {}
            if result.get("ok") is False and failure:
                self._run_code = str(failure.get("code") or "")
        elif kind == "message.completed":
            for item in payload.get("attachments") or []:
                if isinstance(item, dict) and isinstance(item.get("id"), str):
                    self._run_result.append(item["id"])
        elif kind == "run.state" and payload.get("state") in {"completed", "failed", "interrupted", "cancelled"}:
            state, results, code = payload["state"], list(self._run_result), self._run_code
            self._run_id = ""
            self._phase = ""
            if state == "completed" and results:
                self._strokes = []
                self._prepared = {}
                self._text = ""
                self._references = []
                self._last = {}
                self._render_overlay()
                self._load_versions(results[0], select=results[0])
            elif state == "cancelled":
                self._error = {"code": "cancelled", "text": tr("Modifica fermata.")}
            elif state == "completed":
                self._fail({"message": tr("Il modello ha risposto senza un'immagine.")}, code=code)
            else:
                self._fail({"message": str(payload.get("error") or "")}, code=code or "request_failed")
            self.selectionChanged.emit()
            self.changed.emit()

    # ------------------------------------------------------------------------ saving a copy
    @qt_property(str, notify=changed)
    def suggestedName(self) -> str:
        stem = Path(str(self._version(self._selected).get("name") or "")).stem or "kira-immagine"
        return stem + ".png"

    @Slot(str)
    def saveCopy(self, url: str) -> None:
        """Save the chosen version as PNG where the user chose; nothing else is written."""
        destination = QUrl(url)
        if not destination.isLocalFile():
            self.workspace._problem(tr("Scegli un file locale in cui salvare l'immagine."))
            return
        target = Path(destination.toLocalFile())
        row = self._version(self._selected)
        private = QUrl(self.workspace.imagePreview(row)).toLocalFile()
        project = self.workspace.project
        roots = [self.workspace.paths.artifacts, *([Path(str(project["root"]))] if project.get("root") else [])]
        recorded = str(row.get("path") or "")

        def write() -> str:
            source = ""
            # The saved original when it is a picture where Kira keeps them; else the private copy.
            with contextlib.suppress(OSError, ValueError):
                file = Path(recorded)
                if (recorded and file.is_absolute() and not file.is_symlink()
                        and file.suffix.casefold() in {".png", ".jpg", ".jpeg", ".webp"}):
                    resolved = file.resolve(strict=True)
                    if resolved.is_file() and any(resolved.is_relative_to(root.resolve()) for root in roots):
                        source = str(resolved)
            source = source or private
            if not source:
                raise ValueError(tr("L'immagine non è più disponibile su questo computer."))
            reader = QImageReader(source)
            reader.setAutoTransform(True)
            image = reader.read()
            if image.isNull():
                raise ValueError(tr("L'immagine non si può leggere."))
            final = target if target.suffix.casefold() == ".png" else target.with_name(target.name + ".png")
            if final != target and final.exists():
                raise ValueError(tr("Esiste già {name}: scegli un altro nome.", name=final.name))
            output = QSaveFile(str(final))
            # PySide accepts the format only as text here (as Kira's other PNG writers do).
            saved = output.open(QIODevice.OpenModeFlag.WriteOnly) \
                and image.save(output, "PNG")  # type: ignore[call-overload]
            if not saved or not output.commit():
                output.cancelWriting()
                raise ValueError(tr("Impossibile salvare l'immagine in {path}.", path=str(final)))
            return str(final)

        self.workspace._background(write, lambda saved: self.workspace._problem(
            tr("Immagine salvata: {path}", path=saved)))
