"""The interface of reduced photos: what the cards say, the byte targets, the refusals in plain words.

Real Qt, synthetic photos, a client that imports locally: nothing is sent anywhere.
"""

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QUrl
from PySide6.QtQml import QQmlEngine
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtTest import QTest

from kira.domain.paths import Paths
from kira.service import image_attachments as limits
from kira.service.image_attachments import ImageAttachments, validate_metadata
from kira.ui.attachments import AttachmentInputs
from kira.ui.controller import Workspace
from kira.ui.drafts import DraftStore
from kira.ui.i18n import Localization
from kira.ui.service_errors import attachment_error_text
from test_photo_attach_reduce import photo, write
from test_ui_image_editor import App, evaluate, open_editor
from test_ui_image_inputs import Receiver, metadata, view  # noqa: F401

QQuickStyle.setStyle("Basic")
MiB = 1024 * 1024


def reduced(row: dict, width=2560, height=1920, original=(4032, 3024)) -> dict:
    return {**row, "width": width, "height": height, "original_width": original[0],
            "original_height": original[1]}


@pytest.fixture
def ui(qapp, qtbot, qtlog, tmp_path):
    made: list[App] = []

    def build():
        made.append(App(tmp_path / f"app{len(made)}"))
        qtbot.wait(60)
        return made[-1]

    yield build
    for each in made:
        each.close()
    problems = [record.message for record in qtlog.records
                if "binding loop" in record.message.lower() or "ImageAttachments.qml" in record.message]
    assert not problems, problems[:5]


# ---------------------------------------------------------------------------------- cards
@pytest.mark.parametrize("size", [(1380, 900), (1093, 614)])
def test_the_card_of_a_reduced_photo_says_so_in_the_text_field_and_in_the_message(ui, qtbot, size):
    app = ui()
    app.window.resize(*size)
    composer = reduced(metadata(app.view, "IMG_2041.jpg"))
    assert app.view.addDraftImage(composer, ("project", "chat"))
    sent = reduced(metadata(app.view, "IMG_2042.jpg"), 1536, 2048, (3024, 4032))
    app.view.transcript.append(kind="user", title="TU", body="Guarda", runId="first", attachments=[sent])
    small = metadata(app.view, "logo.png")
    app.view.transcript.append(kind="user", title="TU", body="E questa", runId="first", attachments=[small])
    qtbot.wait(120)
    for language, words in (("it", ("2560 × 1920 · ridotta da 4032 × 3024", "1536 × 2048 · ridotta da 3024 × 4032")),
                            ("en", ("2560 × 1920 · reduced from 4032 × 3024", "1536 × 2048 · reduced from 3024 × 4032"))):
        app.localization.setLanguage(language)
        qtbot.wait(60)
        for row, expected in zip((composer, sent), words):
            line = app.find("imageSize_" + row["id"])
            assert line is not None and line.isVisible(), row["name"]
            assert line.property("text") == expected and not line.property("truncated"), (language, expected)
        # A photo that was not reduced keeps its plain size.
        assert app.find("imageSize_" + small["id"]).property("text") == "12 × 8"
    app.localization.setLanguage("it")
    line = app.find("imageSize_" + composer["id"])
    assert evaluate(line, "Accessible.description") == (
        "Kira ha ridotto la foto quanto serviva per allegarla. Il file sul tuo computer non cambia.")
    QTest.mouseMove(app.window, line.mapToScene(line.boundingRect().center()).toPoint())
    tip = next(child for child in line.children() if child.objectName() == "literalToolTip")
    qtbot.waitUntil(lambda: tip.property("visible") is True, timeout=2000)
    QTest.mouseMove(app.window, QPoint(5, 5))


def test_the_original_size_survives_a_restart_of_the_draft(view):  # noqa: F811
    workspace, _ = view
    row = reduced(metadata(workspace))
    assert workspace.addDraftImage(row, ("project", "chat"))
    assert DraftStore(workspace.paths.config).images[("project", "chat")] == [row]
    reopened = Workspace(workspace.paths)
    reopened._project, reopened._session = workspace.project, workspace._session
    assert reopened.draftImages == [row]
    reopened.close()
    reopened.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


# ------------------------------------------------------------------- four photos, one message
def test_four_large_photos_attach_and_send(view, qtbot, tmp_path, monkeypatch):  # noqa: F811
    workspace, calls = view
    workspace.paths.data.mkdir(parents=True, exist_ok=True)  # the service makes it in the app
    store = ImageAttachments(workspace.paths.data / "image-attachments")
    targets = []

    def request(*args):
        calls.append(args)
        if args[0] == "attachment.import":
            targets.append(args[1]["max_bytes"])
            args[2]({"attachment": store.import_file(args[1]["path"], args[1]["max_bytes"])})

    monkeypatch.setattr(workspace.client, "request", request)
    bridge = AttachmentInputs(workspace.paths.data, workspace=workspace)
    target = Receiver()
    files = [write(tmp_path / f"IMG_{number}.png", photo(3000, 2250)) for number in range(4)]
    assert all(path.stat().st_size > limits.MAX_IMAGE_BYTES for path in files)
    bridge.importUrls(target, [QUrl.fromLocalFile(str(path)) for path in files])
    qtbot.waitUntil(lambda: len(workspace.draft_image_ids()) == 4 and not target.property("attachmentBusy"),
                    timeout=120_000)
    assert not target.property("attachmentError")
    assert targets[0] == 8 * MiB and all(value >= 2 * MiB for value in targets)
    rows = workspace.draftImages
    assert sum(row["bytes"] for row in rows) <= limits.MAX_MESSAGE_BYTES
    assert all((row["original_width"], row["original_height"]) == (3000, 2250) for row in rows)
    validate_metadata([{key: value for key, value in row.items() if key != "preview_url"}
                       | {"preview_url": ""} for row in rows])
    workspace.send("Guarda queste foto")
    request_ = calls[-1]
    assert request_[0] == "run.start" and request_[1]["attachments"] == [row["id"] for row in rows]
    bridge.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_an_import_is_not_asked_when_the_message_has_no_room_left(view, qtbot):  # noqa: F811
    workspace, calls = view
    full = [{**metadata(workspace), "bytes": 7 * MiB}, {**metadata(workspace), "bytes": 7 * MiB},
            {**metadata(workspace), "bytes": 1 * MiB + 900 * 1024}]
    workspace._draft_images[("project", "chat")] = full  # saved before this change
    bridge = AttachmentInputs(workspace.paths.data, workspace=workspace)
    target = Receiver()
    bridge.importUrls(target, [QUrl(metadata(workspace)["preview_url"])])
    qtbot.waitUntil(lambda: bool(target.property("attachmentError")))
    assert not any(call[0] == "attachment.import" for call in calls)
    assert target.property("attachmentError") == (
        "Le immagini di questo messaggio occupano già quasi 16 MiB: rimuovine una per allegarne un'altra.")
    bridge.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


# -------------------------------------------------------------------------------- refusals
REFUSALS = {
    limits.NOT_AN_IMAGE: ("Questo file non è un'immagine che Kira sa allegare",
                          "This file is not an image Kira can attach"),
    limits.HEIF_PHOTO: ("Kira non legge le foto HEIC", "Kira cannot read HEIC photos"),
    limits.ANIMATED: ("Le immagini animate non si possono allegare", "Animated images cannot be attached"),
    limits.EMPTY_FILE: ("Il file dell'immagine è vuoto.", "The image file is empty."),
    limits.TOO_MANY_BYTES: ("Il file supera 32 MiB", "The file is larger than 32 MiB"),
    limits.TOO_MANY_PIXELS: ("La foto ha più di 250 milioni di pixel", "The photo has more than 250 million pixels"),
    limits.WHOLE_PIXELS: ("Un'immagine PNG, WebP o GIF può avere al massimo 32 milioni di pixel",
                          "A PNG, WebP or GIF image can have at most 32 million pixels"),
    limits.DAMAGED: ("L'immagine è danneggiata o incompleta", "The image is damaged or incomplete"),
    limits.UNDECODABLE: ("L'immagine è danneggiata o incompleta", "The image is damaged or incomplete"),
    limits.TOO_DETAILED: ("Kira non riesce a ridurre questa immagine", "Kira cannot reduce this image"),
    limits.CHANGED: ("Il file è cambiato mentre Kira lo leggeva", "The file changed while Kira was reading it"),
    limits.UNREADABLE: ("Kira non riesce ad aprire il file", "Kira cannot open the file"),
    "Some message the interface does not know": ("Kira non è riuscito ad allegare questa immagine",
                                                 "Kira could not attach this image"),
}


def test_every_refusal_is_explained_in_the_interface_language(qapp, tmp_path):
    view_ = Workspace(Paths(*(tmp_path / part for part in ("config", "data", "state", "runtime"))))
    engine = QQmlEngine()
    localization = Localization(view_, engine)
    try:
        for index, language in enumerate(("it", "en")):
            localization.setLanguage(language)
            for message, words in REFUSALS.items():
                text = attachment_error_text({"code": "INVALID_ATTACHMENT", "message": message})
                assert text.startswith(words[index]), (language, message, text)
                # Never the service's English.
                assert language == "en" or message not in text
        localization.setLanguage("it")
        # Other codes keep the usual summary.
        assert attachment_error_text({"code": "DISCONNECTED", "message": ""}) == "Impossibile importare l'immagine."
    finally:
        localization.setLanguage("it")
        engine.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        view_.close()
        view_.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_the_text_field_shows_the_refusal_in_plain_words(view, qtbot, tmp_path):  # noqa: F811
    workspace, calls = view
    bridge = AttachmentInputs(workspace.paths.data, workspace=workspace)
    target = Receiver()
    heic = tmp_path / "IMG_0001.HEIC"
    heic.write_bytes(b"\0\0\0\x18ftypheic\0\0\0\0mif1heic" + b"\0" * 64)
    bridge.importUrls(target, [QUrl.fromLocalFile(str(heic))])
    # An iPhone photo goes to the service like any image, which says why it cannot read it.
    qtbot.waitUntil(lambda: any(call[0] == "attachment.import" for call in calls))
    call = next(call for call in calls if call[0] == "attachment.import")
    assert call[1] == {"path": str(heic), "max_bytes": 8 * MiB}
    call[3]({"code": "INVALID_ATTACHMENT", "message": limits.HEIF_PHOTO})
    error = target.property("attachmentError")
    assert error.startswith("Kira non legge le foto HEIC") and "JPEG" in error and limits.HEIF_PHOTO not in error
    assert not workspace.draft_image_ids()
    bridge.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


# ------------------------------------------------------------------- references in the editor
def test_references_of_the_editor_are_reduced_to_their_share_and_refusals_are_explained(ui, qtbot, tmp_path):
    app = ui()
    open_editor(app, qtbot)
    references = [write(tmp_path / f"ref{number}.png", photo(40, 30)) for number in range(2)]
    app.editor.addReferences([QUrl.fromLocalFile(str(path)).toString() for path in references])
    imports = [call for call in app.calls if call[0] == "attachment.import"]
    assert [Path(call[1]["path"]).name for call in imports] == ["ref0.png", "ref1.png"]
    # The editor's own picture first, then each reference keeps room for those that may follow.
    first, second = (call[1]["max_bytes"] for call in imports)
    assert limits.MIN_IMAGE_BYTES <= second <= first <= limits.MAX_IMAGE_BYTES
    imports[0][3]({"code": "INVALID_ATTACHMENT", "message": limits.ANIMATED})
    assert app.find("imageEditorNotice").property("text") == (
        "Le immagini animate non si possono allegare: scegli un'immagine ferma.")


def test_an_image_picked_with_another_file_is_attached_and_the_file_named(view, qtbot, tmp_path):  # noqa: F811
    workspace, calls = view
    bridge = AttachmentInputs(workspace.paths.data, workspace=workspace)
    target = Receiver()
    notes = tmp_path / "note.txt"
    notes.write_text("Note")
    row = metadata(workspace)
    bridge.importUrls(target, [QUrl(row["preview_url"]), QUrl.fromLocalFile(str(notes))])
    qtbot.waitUntil(lambda: any(call[0] == "attachment.import" for call in calls))
    call = next(call for call in calls if call[0] == "attachment.import")
    call[2]({"attachment": row})
    # The image joins the draft, the other file is named in the text, the field is free again.
    assert workspace.draft_image_ids() == [row["id"]]
    assert target.property("text").endswith(str(notes)) and not target.property("attachmentError")
    assert not target.property("attachmentBusy")
    bridge.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
