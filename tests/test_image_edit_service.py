"""Picture edits through the service: prepared pictures, checked turns, recomposed answers, versions."""

import asyncio
import hashlib
import json
import os
import stat
import tempfile
import uuid
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
import pytest_asyncio
from PySide6.QtCore import QBuffer, QIODevice, QRect
from PySide6.QtGui import QColor, QImage, QPainter

from kira.domain.contracts import KiraError
from kira.domain.paths import Paths
from kira.service.generated_images import FOLDER
from kira.service.server import Service
from test_image_edit import answer_like, color, scene

#: A round dot over the "cup" of the synthetic scene: the zone is a circle of radius 15.
STROKES = [{"mode": "paint", "size": 30, "points": [[160, 120]]}]


def png(image: QImage) -> bytes:
    output = QBuffer()
    output.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(output, "PNG")  # type: ignore[call-overload]
    return bytes(output.data().data())


def decoded(data: bytes) -> QImage:
    image = QImage()
    assert image.loadFromData(data)
    return image


class EditBackend:
    """Stands in for Kira Cloud: keeps what each turn receives, answers with the queued picture."""

    def __init__(self) -> None:
        self.contexts: list = []
        self.received: list[list[QImage]] = []
        self.queued: list[bytes] = []
        self.charge = 0.055
        #: For an account counted by quota: the share of the month the service reported.
        self.quota: float | None = None

    async def run(self, ctx):
        self.contexts.append(ctx)
        parts = ctx.image_inputs.get(ctx.run_id, [])
        import base64
        self.received.append([decoded(base64.b64decode(part["image_url"].split(",", 1)[1])) for part in parts])
        previews = []
        for data in self.queued:
            record = await ctx.save_generated_image(data, "image/png", "tool-" + ctx.run_id)
            preview = record.pop("preview", None)
            if preview:
                previews.append({**preview, "path": record["path"]})
        self.queued = []
        await ctx.emit("usage", {"source": "kira_cloud", "charged_eur": self.charge,
                                 **({"quota_month_pct": self.quota} if self.quota is not None else {})})
        await ctx.emit("message.completed", {"content": "", "item_id": "item-" + ctx.run_id,
                                             **({"attachments": previews} if previews else {})})
        return {"state": "completed"}

    async def close(self) -> None:
        pass


@pytest_asyncio.fixture
async def app(monkeypatch, tmp_path):
    with tempfile.TemporaryDirectory(prefix="kira-edits-") as directory:
        monkeypatch.setenv("KIRA_HOME", directory)
        backend = EditBackend()
        service = Service(Paths.from_env(), backend_factory=lambda *args: backend)
        await service.start()
        root = tmp_path / "project"
        root.mkdir()
        project = (await service.dispatch("project.create", {"name": "Edits", "root": str(root)}))["project"]
        await service.dispatch("project.update", {"project_id": project["id"], "permission": "project_write"})
        yield service, backend, project, root
        await service.close()


async def chat(service, project, backend: str = "kira_cloud"):
    return (await service.dispatch("session.create", {
        "project_id": project["id"], "backend": backend, "model": "nano-banana-3", "settings": {}}))["session"]


async def turn(service, session, prompt: str, request_id: str, *, wait: float = 10, **extra):
    """One turn to its end. ``wait`` bounds it: a photo of 12 MP is recomposed at full size,
    seconds of work that a busy computer (the whole suite) can stretch several times over."""
    result = await service.dispatch("run.start", {"session_id": session["id"], "prompt": prompt,
                                                  "request_id": request_id, "mode": "execute", **extra})
    task = service.tasks.get(result["run"]["id"])
    if task:
        await asyncio.wait_for(asyncio.shield(task), wait)
    finished = service.store.one("runs", result["run"]["id"])
    assert finished["state"] == "completed", finished.get("error")
    return result["run"]


def answer_of(service, run) -> dict:
    (row,) = service.store.all("SELECT payload FROM events WHERE run_id=? AND type='message.completed'", (run["id"],))
    (picture,) = row["payload"]["attachments"]
    return picture


def private(service, identity: str) -> Path:
    return service.paths.data / "image-attachments" / (identity + ".png")


async def generated(service, backend, session, image: QImage | None = None) -> dict:
    backend.queued = [png(image or scene())]
    return answer_of(service, await turn(service, session, "Una scrivania", "make-" + str(uuid.uuid4())))


async def test_select_prepares_private_pictures_and_keeps_the_recomposed_answer(app):
    service, backend, project, root = app
    session = await chat(service, project)
    source = await generated(service, backend, session)
    original = private(service, source["id"]).read_bytes()

    prepared = await service.dispatch("image_edit.prepare", {
        "session_id": session["id"], "source": source["id"], "tool": "select", "strokes": STROKES})
    edit = prepared["image_edit"]
    (highlight,) = prepared["attachments"]
    assert edit == {"tool": "select", "source": source["id"], "mask": edit["mask"], "highlight": highlight["id"]}
    # Prepared on this computer, in the private cache, owned and read-only, like every attachment.
    for identity in (edit["mask"], highlight["id"]):
        info = private(service, identity).stat()
        assert stat.S_IMODE(info.st_mode) == 0o400 and info.st_uid == os.getuid()
    copy = decoded(private(service, highlight["id"]).read_bytes())
    assert (copy.width(), copy.height()) == (320, 240) and color(copy, 160, 104) == (255, 0, 200)
    mask = decoded(private(service, edit["mask"]).read_bytes())
    assert color(mask, 160, 120) == (255, 255, 255) and color(mask, 10, 10) == (0, 0, 0)
    saved = service.image_inputs.metadata([highlight["id"], edit["mask"]])
    assert saved[0]["edit"] == {"kind": "highlight", "session_id": session["id"], "source": source["id"],
                                "mask": edit["mask"]}
    assert saved[1]["edit"] == {"kind": "mask", "session_id": session["id"], "source": source["id"]}

    prompt = "Seleziona — Nella prima immagine cambia solo la zona evidenziata nella seconda: tazza blu. Lascia tutto il resto com'è."
    backend.queued = [png(answer_like(scene(), 360, 270, recolor=QRect(130, 90, 60, 60)))]
    run = await turn(service, session, prompt, "edit-1", attachments=[source["id"], highlight["id"]],
                     image_edit={**edit, "note": "tazza blu"})
    ctx = backend.contexts[-1]
    # The format is never set for a selection; the pictures are the turn's own, in order.
    assert ctx.image_edit == {"tool": "select"}
    sent = backend.received[-1]
    assert [(image.width(), image.height()) for image in sent] == [(320, 240), (320, 240)]
    assert color(sent[1], 160, 104) == (255, 0, 200) and color(sent[0], 160, 104) == color(scene(), 160, 104)
    # The mask itself is never sent.
    assert service.image_inputs.linked("run", run["id"]) == [source["id"], highlight["id"]]
    (user,) = service.store.all("SELECT payload FROM events WHERE run_id=? AND type='message.user'", (run["id"],))
    assert user["payload"]["image_edit"] == {**edit, "note": "tazza blu"}

    result = answer_of(service, run)
    assert result["edit"] == {"kind": "result", "tool": "select", "source": source["id"], "outcome": "recomposed"}
    kept = decoded(private(service, result["id"]).read_bytes())
    assert (kept.width(), kept.height()) == (320, 240)
    assert color(kept, 10, 10) == color(scene(), 10, 10) and color(kept, 300, 200) == color(scene(), 300, 200)
    blue = color(kept, 160, 120)
    assert blue[2] > 200 and blue[0] < 60
    # The project file is the recomposed picture too; the source is never touched.
    on_disk = Path(result["path"])
    assert on_disk.parent == root / FOLDER and decoded(on_disk.read_bytes()).width() == 320
    assert private(service, source["id"]).read_bytes() == original

    versions = await service.dispatch("image_edit.versions", {"session_id": session["id"], "image_id": result["id"]})
    assert versions["root"] == source["id"]
    first, second = versions["versions"]
    assert first["id"] == source["id"] and first["parent"] == "" and first["tool"] == ""
    assert first["cost"] == {"eur": None, "usd": None} and first["model"] == "nano-banana-3"
    assert second["parent"] == source["id"] and second["tool"] == "select" and second["outcome"] == "recomposed"
    assert second["cost"] == {"eur": 0.055, "usd": None} and second["note"] == "tazza blu"
    assert second["path"] == result["path"] and second["width"] == 320
    # Asking from the original lists the same family.
    again = await service.dispatch("image_edit.versions", {"session_id": session["id"], "image_id": source["id"]})
    assert [row["id"] for row in again["versions"]] == [source["id"], result["id"]]


async def test_an_answer_with_another_framing_is_kept_and_said(app):
    service, backend, project, _ = app
    session = await chat(service, project)
    source = await generated(service, backend, session)
    prepared = await service.dispatch("image_edit.prepare", {
        "session_id": session["id"], "source": source["id"], "tool": "erase", "strokes": STROKES})
    moved = answer_like(scene(), 320, 240, shift=30)
    backend.queued = [png(moved)]
    run = await turn(service, session, "Cancella", "erase-1", attachments=[source["id"], prepared["attachments"][0]["id"]],
                     image_edit=prepared["image_edit"])
    result = answer_of(service, run)
    assert result["edit"]["outcome"] == "model_image"
    kept = decoded(private(service, result["id"]).read_bytes())
    assert color(kept, 10, 10) == color(moved, 10, 10) != color(scene(), 10, 10)


async def test_format_sends_only_the_canvas_with_the_chosen_ratio(app):
    service, backend, project, _ = app
    session = await chat(service, project)
    source = await generated(service, backend, session)
    prepared = await service.dispatch("image_edit.prepare", {
        "session_id": session["id"], "source": source["id"], "tool": "format", "ratio": "16:9"})
    (canvas,) = prepared["attachments"]
    assert prepared["image_edit"] == {"tool": "format", "source": source["id"], "canvas": canvas["id"], "ratio": "16:9"}
    assert (canvas["width"], canvas["height"]) == (427, 240)
    metadata = service.image_inputs.metadata([canvas["id"]])[0]["edit"]
    assert metadata["ratio"] == "16:9" and metadata["size"] == [427, 240] and metadata["box"] == [54, 0, 320, 240]

    sides = decoded(private(service, canvas["id"]).read_bytes())
    painter = QPainter(sides)
    painter.fillRect(QRect(0, 0, 54, 240), QColor(240, 200, 120))
    painter.fillRect(QRect(374, 0, 53, 240), QColor(240, 200, 120))
    painter.end()
    backend.queued = [png(sides.scaled(448, 252))]
    # Numbers in the user's own words never decide the format.
    run = await turn(service, session, "Allarga la scena al formato 16:9 riempiendo le zone vuote in modo coerente: un poster 4:3.",
                     "format-1", attachments=[canvas["id"]], image_edit=prepared["image_edit"])
    assert backend.contexts[-1].image_edit == {"tool": "format", "aspect_ratio": "16:9"}
    assert [(image.width(), image.height()) for image in backend.received[-1]] == [(427, 240)]
    result = answer_of(service, run)
    kept = decoded(private(service, result["id"]).read_bytes())
    assert result["edit"]["outcome"] == "recomposed" and (kept.width(), kept.height()) == (427, 240)
    assert color(kept, 54 + 100, 120) == color(scene(), 100, 120)
    with pytest.raises(KiraError, match="already has this format"):
        await service.dispatch("image_edit.prepare", {
            "session_id": session["id"], "source": source["id"], "tool": "format", "ratio": "4:3"})


async def test_describe_sends_only_the_chosen_version_and_never_the_chats_other_pictures(app):
    service, backend, project, _ = app
    session = await chat(service, project)
    first = await generated(service, backend, session)
    backend.queued = [png(scene(160, 120))]
    later = answer_of(service, await turn(service, session, "Un'altra", "make-later"))
    backend.queued = [png(scene(400, 300))]
    run = await turn(service, session, "Descrivi — Modifica l'immagine allegata: aggiungi un vaso", "describe-1",
                     attachments=[first["id"]], image_edit={"tool": "describe", "source": first["id"]})
    ctx = backend.contexts[-1]
    assert ctx.image_edit == {"tool": "describe"}
    # The chosen version only: the latest picture of the chat is not added.
    assert [(image.width(), image.height()) for image in backend.received[-1]] == [(320, 240)]
    assert later["id"] != first["id"]
    result = answer_of(service, run)
    assert result["edit"] == {"kind": "result", "tool": "describe", "source": first["id"]}
    kept = decoded(private(service, result["id"]).read_bytes())
    assert (kept.width(), kept.height()) == (400, 300)  # describe keeps the model's picture as it is


async def test_foreign_pictures_wrong_order_and_limits_are_refused_before_anything_starts(app):
    service, backend, project, _ = app
    session = await chat(service, project)
    other = await chat(service, project)
    source = await generated(service, backend, session)
    foreign = await generated(service, backend, other)
    runs_before = len(service.store.all("SELECT id FROM runs"))

    async def refused(code: str, **params):
        with pytest.raises(KiraError) as raised:
            await service.dispatch("run.start", {"session_id": session["id"], "prompt": "Modifica",
                                                 "request_id": "refused-" + str(len(params)) + code, **params})
        assert raised.value.code == code, raised.value

    # Another chat's picture, or a user attachment, is not a picture of this chat.
    with pytest.raises(KiraError) as raised:
        await service.dispatch("image_edit.prepare", {"session_id": session["id"], "source": foreign["id"],
                                                      "tool": "select", "strokes": STROKES})
    assert raised.value.code == "INVALID_ATTACHMENT"
    await refused("INVALID_ATTACHMENT", attachments=[foreign["id"]],
                  image_edit={"tool": "describe", "source": foreign["id"]})
    other_prepared = await service.dispatch("image_edit.prepare", {
        "session_id": other["id"], "source": foreign["id"], "tool": "select", "strokes": STROKES})
    prepared = await service.dispatch("image_edit.prepare", {
        "session_id": session["id"], "source": source["id"], "tool": "select", "strokes": STROKES})
    highlight = prepared["attachments"][0]["id"]
    # A highlighted copy made for another chat, or for another selection, does not fit.
    await refused("INVALID_ATTACHMENT", attachments=[source["id"], other_prepared["image_edit"]["highlight"]],
                  image_edit={**prepared["image_edit"], "highlight": other_prepared["image_edit"]["highlight"]})
    second = await service.dispatch("image_edit.prepare", {
        "session_id": session["id"], "source": source["id"], "tool": "select", "strokes": STROKES})
    await refused("INVALID_ATTACHMENT", attachments=[source["id"], highlight],
                  image_edit={**prepared["image_edit"], "mask": second["image_edit"]["mask"]})
    # The editor's pictures come first and in order; a mask is never sent.
    await refused("INVALID_ATTACHMENT", attachments=[highlight, source["id"]], image_edit=prepared["image_edit"])
    await refused("INVALID_ATTACHMENT", attachments=[source["id"]], image_edit=prepared["image_edit"])
    await refused("INVALID_ATTACHMENT", attachments=[source["id"], highlight, prepared["image_edit"]["mask"]],
                  image_edit=prepared["image_edit"])
    # Unknown or incomplete edits, and more than four pictures, are refused with a reason.
    await refused("INVALID_ARGUMENT", attachments=[source["id"]], image_edit={"tool": "paint", "source": source["id"]})
    await refused("INVALID_ARGUMENT", attachments=[source["id"]], image_edit={"tool": "select", "source": source["id"]})
    await refused("INVALID_ARGUMENT", attachments=[source["id"]],
                  image_edit={"tool": "describe", "source": source["id"], "ratio": "16:9"})
    await refused("INVALID_ATTACHMENT", attachments=[source["id"], highlight, *[foreign["id"]] * 3],
                  image_edit=prepared["image_edit"])
    # An edit has words: the picture alone is not a request.
    with pytest.raises(KiraError):
        await service.dispatch("run.start", {"session_id": session["id"], "prompt": "", "request_id": "empty",
                                             "attachments": [source["id"]],
                                             "image_edit": {"tool": "describe", "source": source["id"]}})
    # Strokes outside the picture, an empty selection, or a format with strokes: nothing is prepared.
    for params in ({"tool": "select", "strokes": [{"mode": "paint", "size": 10, "points": [[999, 1]]}]},
                   {"tool": "erase", "strokes": [{"mode": "paint", "size": 10, "points": [[50, 50]]},
                                                 {"mode": "erase", "size": 40, "points": [[50, 50]]}]},
                   {"tool": "format", "ratio": "16:9", "strokes": STROKES},
                   {"tool": "describe"}, {"tool": "format", "ratio": "5:7"}):
        with pytest.raises(KiraError):
            await service.dispatch("image_edit.prepare", {"session_id": session["id"], "source": source["id"], **params})
    assert len(service.store.all("SELECT id FROM runs")) == runs_before


async def test_edits_run_only_in_kira_cloud_chats_and_replays_must_match(app):
    service, backend, project, _ = app
    session = await chat(service, project)
    source = await generated(service, backend, session)
    describe = {"tool": "describe", "source": source["id"]}
    backend.queued = [png(scene())]
    run = await turn(service, session, "Modifica: più luce", "same-request", attachments=[source["id"]], image_edit=describe)
    # The same request again is the same turn; with another edit it is a conflict.
    again = await service.dispatch("run.start", {"session_id": session["id"], "prompt": "Modifica: più luce",
                                                 "request_id": "same-request", "attachments": [source["id"]],
                                                 "image_edit": describe, "mode": "execute"})
    assert again["run"]["id"] == run["id"]
    with pytest.raises(KiraError) as raised:
        await service.dispatch("run.start", {"session_id": session["id"], "prompt": "Modifica: più luce",
                                             "request_id": "same-request", "attachments": [source["id"]],
                                             "image_edit": {"tool": "style", "source": source["id"]}, "mode": "execute"})
    assert raised.value.code == "CONFLICT"
    with pytest.raises(KiraError) as raised:
        await service.dispatch("run.start", {"session_id": session["id"], "prompt": "Modifica: più luce",
                                             "request_id": "same-request", "attachments": [source["id"]], "mode": "execute"})
    assert raised.value.code == "CONFLICT"

    # A chat of another provider never runs an edit.
    other = await chat(service, project, backend="ollama")
    with pytest.raises(KiraError):
        await service.dispatch("run.start", {"session_id": other["id"], "prompt": "Modifica", "request_id": "ollama",
                                             "attachments": [source["id"]], "image_edit": describe})
    with pytest.raises(KiraError) as raised:
        await service.dispatch("image_edit.versions", {"session_id": other["id"], "image_id": source["id"]})
    assert raised.value.code == "NOT_FOUND"


async def test_each_version_has_its_parent_its_tool_and_its_real_cost(app):
    service, backend, project, _ = app
    session = await chat(service, project)
    source = await generated(service, backend, session)
    backend.queued = [png(scene())]
    backend.charge = 0.0512
    first = answer_of(service, await turn(service, session, "Stile", "style-1", attachments=[source["id"]],
                                          image_edit={"tool": "style", "source": source["id"], "note": "Acquerello"}))
    backend.queued = [png(scene())]
    backend.charge = 0.0526
    second = answer_of(service, await turn(service, session, "Descrivi", "describe-2", attachments=[first["id"]],
                                           image_edit={"tool": "describe", "source": first["id"]}))
    backend.queued = [png(scene())]
    sibling = answer_of(service, await turn(service, session, "Descrivi", "describe-3", attachments=[source["id"]],
                                            image_edit={"tool": "describe", "source": source["id"]}))
    unrelated = await generated(service, backend, session, scene(200, 100))
    versions = (await service.dispatch("image_edit.versions",
                                       {"session_id": session["id"], "image_id": second["id"]}))["versions"]
    assert [row["id"] for row in versions] == [source["id"], first["id"], second["id"], sibling["id"]]
    assert [row["parent"] for row in versions] == ["", source["id"], first["id"], source["id"]]
    assert [row["tool"] for row in versions] == ["", "style", "describe", "describe"]
    assert [row["cost"]["eur"] for row in versions] == [None, 0.0512, 0.0526, 0.0526]
    assert versions[1]["note"] == "Acquerello"
    assert unrelated["id"] not in json.dumps(versions)
    # Every listed version can be shown: Kira's private copy is there and unchanged.
    for row in versions:
        data = private(service, row["id"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == row["sha256"]


# ------------------------------------------------------------------------- the user's photos
def photo_file(directory: Path, image: QImage, name: str = "foto.png", *, fmt: bytes = b"png",
               rotate: bool = False) -> Path:
    """A photo on disk, as the user picks it; a JPEG may carry the phone's EXIF orientation."""
    from PySide6.QtGui import QImageIOHandler, QImageWriter
    path = directory / name
    writer = QImageWriter(str(path), fmt)
    if rotate:
        writer.setTransformation(QImageIOHandler.Transformation.TransformationRotate90)
    if fmt == b"jpeg":
        writer.setQuality(95)
    assert writer.write(image), writer.errorString()
    return path


async def attach(service, path: Path) -> dict:
    """The photo saved in the private cache, as the composer's «+» does: sent nowhere yet."""
    return (await service.dispatch("attachment.import", {"path": str(path)}))["attachment"]


async def test_a_photo_of_the_composer_is_edited_and_becomes_the_root_of_its_versions(app, tmp_path):
    service, backend, project, _ = app
    session = await chat(service, project)
    other = await chat(service, project)
    photo = await attach(service, photo_file(tmp_path, scene()))

    # Not sent yet: one version, the original, made by no model.
    versions = await service.dispatch("image_edit.versions", {"session_id": session["id"], "image_id": photo["id"]})
    assert versions["root"] == photo["id"]
    (only,) = versions["versions"]
    assert only["origin"] == "draft" and only["parent"] == "" and only["run_id"] == "" and only["model"] == ""

    prepared = await service.dispatch("image_edit.prepare", {
        "session_id": session["id"], "source": photo["id"], "tool": "select", "strokes": STROKES})
    assert "reduced" not in prepared["image_edit"]  # a small photo goes to the model as it is
    (highlight,) = prepared["attachments"]
    backend.queued = [png(answer_like(scene(), 360, 270, recolor=QRect(130, 90, 60, 60)))]
    run = await turn(service, session, "Seleziona — tazza blu", "photo-1",
                     attachments=[photo["id"], highlight["id"]], image_edit=prepared["image_edit"])
    result = answer_of(service, run)
    assert result["edit"] == {"kind": "result", "tool": "select", "source": photo["id"], "outcome": "recomposed"}
    kept = decoded(private(service, result["id"]).read_bytes())
    assert color(kept, 10, 10) == color(scene(), 10, 10) and color(kept, 160, 120)[2] > 200

    # Sent with its first edit, the photo is a photo of this chat: the root of the versions.
    versions = await service.dispatch("image_edit.versions", {"session_id": session["id"], "image_id": result["id"]})
    assert versions["root"] == photo["id"]
    assert [(row["id"], row["origin"], row["parent"]) for row in versions["versions"]] == [
        (photo["id"], "photo", ""), (result["id"], "generated", photo["id"])]
    assert versions["versions"][0]["model"] == "" and versions["versions"][1]["model"] == "nano-banana-3"
    # The highlighted copy went with the same message, but it is never a version.
    assert highlight["id"] not in json.dumps(versions)
    again = await service.dispatch("image_edit.prepare", {
        "session_id": session["id"], "source": photo["id"], "tool": "erase", "strokes": STROKES})
    assert again["image_edit"]["source"] == photo["id"]

    # Another chat never edits it, nor lists it.
    with pytest.raises(KiraError) as raised:
        await service.dispatch("image_edit.prepare", {"session_id": other["id"], "source": photo["id"],
                                                      "tool": "select", "strokes": STROKES})
    assert raised.value.code == "INVALID_ATTACHMENT"
    with pytest.raises(KiraError) as raised:
        await service.dispatch("image_edit.versions", {"session_id": other["id"], "image_id": photo["id"]})
    assert raised.value.code == "NOT_FOUND"
    with pytest.raises(KiraError) as raised:
        await service.dispatch("run.start", {"session_id": other["id"], "prompt": "Descrivi — più luce",
                                             "request_id": "photo-other", "attachments": [photo["id"]],
                                             "image_edit": {"tool": "describe", "source": photo["id"]}})
    assert raised.value.code == "INVALID_ATTACHMENT"


async def test_a_photo_sent_with_a_message_is_an_original_but_a_prepared_picture_never_is(app, tmp_path):
    service, backend, project, _ = app
    session = await chat(service, project)
    other = await chat(service, project)
    photo = await attach(service, photo_file(tmp_path, scene(), "sent.png"))
    await turn(service, session, "Guarda questa foto", "message-1", attachments=[photo["id"]])

    backend.queued = [png(scene(400, 300))]
    run = await turn(service, session, "Descrivi — Modifica l'immagine allegata: più luce", "photo-describe",
                     attachments=[photo["id"]], image_edit={"tool": "describe", "source": photo["id"]})
    assert answer_of(service, run)["edit"]["source"] == photo["id"]
    versions = await service.dispatch("image_edit.versions", {"session_id": session["id"], "image_id": photo["id"]})
    assert [row["origin"] for row in versions["versions"]] == ["photo", "generated"]

    # A photo of another chat's message is not this chat's.
    foreign = await attach(service, photo_file(tmp_path, scene(), "foreign.png"))
    await turn(service, other, "Un'altra foto", "message-other", attachments=[foreign["id"]])
    with pytest.raises(KiraError) as raised:
        await service.dispatch("image_edit.prepare", {"session_id": session["id"], "source": foreign["id"],
                                                      "tool": "select", "strokes": STROKES})
    assert raised.value.code == "INVALID_ATTACHMENT"

    # The mask, the highlighted copy and the canvas are this chat's too, but never an original.
    selection = await service.dispatch("image_edit.prepare", {
        "session_id": session["id"], "source": photo["id"], "tool": "select", "strokes": STROKES})
    canvas = await service.dispatch("image_edit.prepare", {
        "session_id": session["id"], "source": photo["id"], "tool": "format", "ratio": "16:9"})
    await turn(service, session, "Seleziona — vaso", "photo-select",
               attachments=[photo["id"], selection["image_edit"]["highlight"]], image_edit=selection["image_edit"])
    for prepared in (selection["image_edit"]["mask"], selection["image_edit"]["highlight"],
                     canvas["image_edit"]["canvas"]):
        with pytest.raises(KiraError) as raised:
            await service.dispatch("image_edit.prepare", {"session_id": session["id"], "source": prepared,
                                                          "tool": "select", "strokes": STROKES})
        assert raised.value.code == "INVALID_ATTACHMENT"
        with pytest.raises(KiraError) as raised:
            await service.dispatch("run.start", {"session_id": session["id"], "prompt": "Descrivi — più luce",
                                                 "request_id": "prepared-" + prepared, "attachments": [prepared],
                                                 "image_edit": {"tool": "describe", "source": prepared}})
        assert raised.value.code == "INVALID_ATTACHMENT"
        with pytest.raises(KiraError) as raised:
            await service.dispatch("image_edit.versions", {"session_id": session["id"], "image_id": prepared})
        assert raised.value.code == "NOT_FOUND"


async def test_a_large_photo_goes_to_the_model_reduced_and_is_recomposed_at_full_resolution(app, tmp_path):
    service, backend, project, root = app
    session = await chat(service, project)
    # A phone photo taken upright: the pixels lie on their side, the EXIF orientation turns them.
    lying = scene(4000, 3000)
    painter = QPainter(lying)
    painter.fillRect(QRect(0, 0, 400, 300), QColor(250, 250, 250))  # top left, before turning
    painter.end()
    photo = await attach(service, photo_file(tmp_path, lying, "IMG_0001.jpg", fmt=b"jpeg", rotate=True))
    assert (photo["width"], photo["height"]) == (3000, 4000)
    source = decoded(private(service, photo["id"]).read_bytes())
    assert color(source, 2900, 100)[0] > 240  # the white corner is now at the top right

    zone = [{"mode": "paint", "size": 400, "points": [[1500, 2000]]}]
    prepared = await service.dispatch("image_edit.prepare", {
        "session_id": session["id"], "source": photo["id"], "tool": "select", "strokes": zone})
    edit = prepared["image_edit"]
    reduced, highlight = prepared["attachments"]
    assert edit["reduced"] == reduced["id"] and edit["highlight"] == highlight["id"]
    assert (reduced["width"], reduced["height"]) == (1536, 2048) == (highlight["width"], highlight["height"])
    mask = decoded(private(service, edit["mask"]).read_bytes())
    assert (mask.width(), mask.height()) == (1536, 2048) and color(mask, 768, 1024) == (255, 255, 255)
    assert service.image_inputs.metadata([reduced["id"]])[0]["edit"] == {
        "kind": "reduced", "session_id": session["id"], "source": photo["id"]}

    # The full photo never goes with the edit: only the reduced copy and its highlighted twin.
    with pytest.raises(KiraError) as raised:
        await service.dispatch("run.start", {"session_id": session["id"], "prompt": "Seleziona — un vaso",
                                             "request_id": "large-full", "attachments": [photo["id"], highlight["id"]],
                                             "image_edit": edit})
    assert raised.value.code == "INVALID_ATTACHMENT"
    without = {key: value for key, value in edit.items() if key != "reduced"}
    with pytest.raises(KiraError) as raised:
        await service.dispatch("run.start", {"session_id": session["id"], "prompt": "Seleziona — un vaso",
                                             "request_id": "large-unreduced",
                                             "attachments": [photo["id"], highlight["id"]], "image_edit": without})
    assert raised.value.code == "INVALID_ATTACHMENT"

    # The model answers at its own resolution (864 × 1152), the zone blue.
    answer = answer_like(decoded(private(service, reduced["id"]).read_bytes()), 864, 1152,
                         recolor=QRect(668, 924, 200, 200))
    backend.queued = [png(answer)]
    run = await turn(service, session, "Seleziona — un vaso blu", "large-select", wait=120,
                     attachments=[reduced["id"], highlight["id"]], image_edit=edit)
    sent = backend.received[-1]
    assert [(image.width(), image.height()) for image in sent] == [(1536, 2048), (1536, 2048)]
    result = answer_of(service, run)
    assert result["edit"]["outcome"] == "recomposed"
    # The kept file has the photo's full resolution and its own pixels outside the zone.
    full = decoded(Path(result["path"]).read_bytes())
    assert Path(result["path"]).parent == root / FOLDER
    assert (full.width(), full.height()) == (3000, 4000)
    for x, y in ((2900, 100), (100, 3900), (2900, 3900), (1500, 600)):
        assert color(full, x, y) == color(source, x, y), (x, y)
    assert color(full, 1500, 2000)[2] > 200
    # Kira's private copy, shown in the chat and edited next, is bounded like every preview.
    assert max(result["width"], result["height"]) <= 2048

    # Describe on the large photo: the reduced copy alone.
    described = await service.dispatch("image_edit.prepare", {
        "session_id": session["id"], "source": photo["id"], "tool": "describe"})
    (copy,) = described["attachments"]
    assert described["image_edit"] == {"tool": "describe", "source": photo["id"], "reduced": copy["id"]}
    backend.queued = [png(scene(864, 1152))]
    await turn(service, session, "Descrivi — più luce", "large-describe", wait=120, attachments=[copy["id"]],
               image_edit=described["image_edit"])
    assert [(image.width(), image.height()) for image in backend.received[-1]] == [(1536, 2048)]


async def test_transparent_noisy_and_narrow_photos(app, tmp_path):
    service, backend, project, _ = app
    session = await chat(service, project)

    # Transparency outside the zone stays transparent; the zone is the model's.
    clear = QImage(320, 240, QImage.Format.Format_ARGB32)
    clear.fill(QColor(0, 0, 0, 0))
    painter = QPainter(clear)
    painter.fillRect(QRect(100, 60, 120, 120), QColor(200, 90, 40))
    painter.end()
    photo = await attach(service, photo_file(tmp_path, clear, "logo.png"))
    prepared = await service.dispatch("image_edit.prepare", {
        "session_id": session["id"], "source": photo["id"], "tool": "select", "strokes": STROKES})
    backend.queued = [png(answer_like(clear, 320, 240, recolor=QRect(150, 110, 20, 20)))]
    run = await turn(service, session, "Seleziona — blu", "clear-select",
                     attachments=[photo["id"], prepared["attachments"][0]["id"]], image_edit=prepared["image_edit"])
    kept = decoded(private(service, answer_of(service, run)["id"]).read_bytes())
    assert kept.pixelColor(10, 10).alpha() == 0 and kept.pixelColor(160, 120).alpha() == 255

    # A photo full of noise, close to the 8 MiB of an attachment (saved as RGB, without the
    # alpha channel it does not need): the edit's pictures are reduced until they fit, the
    # recomposed answer keeps the photo's size.
    noise = QImage(1600, 1480, QImage.Format.Format_RGB32)
    noise.fill(QColor(0, 0, 0))
    bits = memoryview(noise.bits())
    bits[:] = os.urandom(len(bits))
    noisy = noise.convertToFormat(QImage.Format.Format_RGB32)
    big = await attach(service, photo_file(tmp_path, noisy, "rumore.png"))
    assert 6 * 1024 * 1024 < big["bytes"] <= 8 * 1024 * 1024
    zone = [{"mode": "paint", "size": 200, "points": [[800, 740]]}]
    prepared = await service.dispatch("image_edit.prepare", {
        "session_id": session["id"], "source": big["id"], "tool": "erase", "strokes": zone})
    sent = prepared["attachments"]
    assert [picture["id"] for picture in sent] == [prepared["image_edit"]["reduced"], prepared["image_edit"]["highlight"]]
    assert sum(picture["bytes"] for picture in sent) <= 12 * 1024 * 1024
    reduced = decoded(private(service, sent[0]["id"]).read_bytes())
    backend.queued = [png(answer_like(reduced, reduced.width(), reduced.height(), recolor=QRect(0, 0, 10, 10)))]
    run = await turn(service, session, "Cancella", "noisy-erase", attachments=[picture["id"] for picture in sent],
                     image_edit=prepared["image_edit"])
    result = answer_of(service, run)
    full = decoded(Path(result["path"]).read_bytes())
    assert (full.width(), full.height()) == (1600, 1480)
    # Noise everywhere: outside the zone the model's soft copy differs, so Kira keeps its picture
    # or the recomposed one; either way the answer is saved and nothing is lost.
    assert result["edit"]["outcome"] in {"recomposed", "model_image"}

    # A very narrow photo: the canvas of a new format stays within the model's size.
    narrow = await attach(service, photo_file(tmp_path, scene(4000, 200), "striscia.png"))
    prepared = await service.dispatch("image_edit.prepare", {
        "session_id": session["id"], "source": narrow["id"], "tool": "format", "ratio": "16:9"})
    (canvas,) = prepared["attachments"]
    assert max(canvas["width"], canvas["height"]) <= 2048 and abs(canvas["width"] / canvas["height"] - 16 / 9) < 0.01
    selected = await service.dispatch("image_edit.prepare", {
        "session_id": session["id"], "source": narrow["id"], "tool": "select",
        "strokes": [{"mode": "paint", "size": 60, "points": [[2000, 100]]}]})
    assert [(picture["width"], picture["height"]) for picture in selected["attachments"]] == [(2048, 102), (2048, 102)]


async def test_an_edit_counted_by_quota_keeps_the_share_the_service_reported(app):
    service, backend, project, _ = app
    session = await chat(service, project)
    source = await generated(service, backend, session)
    backend.queued = [png(scene())]
    backend.quota = 0.4512
    edited = answer_of(service, await turn(service, session, "Descrivi", "quota-1", attachments=[source["id"]],
                                           image_edit={"tool": "describe", "source": source["id"]}))
    versions = (await service.dispatch("image_edit.versions",
                                       {"session_id": session["id"], "image_id": edited["id"]}))["versions"]
    # The real share of the answer (usage.quota), not the estimate shown before the request.
    assert versions[1]["cost"] == {"eur": 0.055, "usd": None, "quota": 0.4512}
    assert "quota" not in versions[0]["cost"]
