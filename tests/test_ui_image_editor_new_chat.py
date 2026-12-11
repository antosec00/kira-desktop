"""A photo in the text field of a new chat, not saved yet: «✎ Modifica» and its first edit.

The chat is saved by the first edit, once, as by a first message. Real Qt, a recording client:
nothing is sent anywhere.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from test_ui_image_editor import app, click, evaluate, picture_copy  # noqa: F401

NEW = ("project", "")


def new_chat(ui, backend="kira_cloud", model="nano-banana-3"):
    """The composer of a new chat in the project: no session until something is sent."""
    ui.view._session = {}
    ui.view._backend, ui.view._model = backend, model
    ui.view._runs.clear()
    ui.view.chatChanged.emit()
    ui.view.changed.emit()


def attach(ui, qtbot, width=400, height=300):
    photo = picture_copy(ui.view, width, height, color="#6a8fb0")
    assert ui.view.addDraftImage({**photo, "preview_url": ui.view.imagePreview(photo)}, NEW)
    qtbot.waitUntil(lambda: (found := ui.find("removeImage_" + photo["id"])) is not None and found.isVisible())
    qtbot.wait(120)  # the composer grows to show the photo
    return photo


def created(ui):
    """The service saves the chat the composer stands for."""
    method, params, received, failed = ui.last("session.create")
    session = {"id": "born", "project_id": "project", "backend": params["backend"], "model": params["model"],
               "settings": params["settings"], "title": ""}
    return params, lambda: received({"session": session}), failed


def test_the_photo_of_a_new_chat_on_kira_cloud_can_be_edited_and_opens_without_the_service(app, qtbot):  # noqa: F811
    ui = app()
    new_chat(ui)
    photo = attach(ui, qtbot)
    button = ui.find("editPhoto_" + photo["id"])
    assert button is not None and button.isVisible() and button.property("text") == "Modifica"
    assert ui.editor.property("chatEditable") is True

    before = len(ui.calls)
    click(ui.window, button)
    qtbot.waitUntil(ui.find("imageEditorPage").isVisible)
    # Nothing is saved or asked to open it: a photo not sent yet has one version, the original.
    assert [call[0] for call in ui.calls[before:]] == []
    assert [row["title"] for row in ui.editor.property("versions")] == ["Originale · la tua foto"]
    assert not ui.find("imageEditorSubmit").property("enabled") or ui.editor.property("canSubmit") is False
    ui.editor.setText("metti un cappello al gatto")
    assert ui.editor.property("canSubmit") is True
    assert ui.view.sessionId == "" and "session.create" not in ui.methods()


def test_the_first_edit_saves_the_chat_once_with_the_editor_model_and_starts(app, qtbot):  # noqa: F811
    ui = app()
    new_chat(ui)
    ui.view.setDraftText("Sistemo questa foto")
    photo = attach(ui, qtbot)
    ui.editor.openPhoto(photo)
    qtbot.waitUntil(ui.find("imageEditorPage").isVisible)
    ui.editor.setModel("seedream")
    ui.editor.setText("rendi la scena notturna")

    submit = ui.find("imageEditorSubmit")
    click(ui.window, submit)
    click(ui.window, submit)  # a second quick click
    ui.editor.submit()        # and one more, straight
    assert ui.methods().count("session.create") == 1
    assert "run.start" not in ui.methods() and "image_edit.prepare" not in ui.methods()
    assert ui.editor.property("busy") is True
    assert ui.editor.property("status") == "Creo la chat della foto…"
    params, answer, _ = created(ui)
    # The editor's model becomes the chat's, as when it is chosen in the chat.
    assert params["project_id"] == "project" and params["backend"] == "kira_cloud" and params["model"] == "seedream"

    answer()
    # The chat is born: the editor stays open on it and the edit goes, once.
    assert ui.view.sessionId == "born" and ui.editor.property("open") is True
    assert ui.methods().count("run.start") == 1 and ui.methods().count("session.create") == 1
    assert "session.configure" not in ui.methods()
    method, start, started, _ = ui.last("run.start")
    assert start["session_id"] == "born" and start["attachments"] == [photo["id"]]
    assert start["image_edit"]["source"] == photo["id"]
    # The text field moved with the chat; the photo too, until the edit starts.
    assert ui.view.draftText == "Sistemo questa foto"
    assert ui.view.draft_image_ids() == [photo["id"]]
    started({"run": {"id": "edit", "project_id": "project", "session_id": "born", "state": "queued",
                     "created_at": "2026-12-10T10:02:00Z"}})
    assert ui.view.draft_image_ids() == []
    assert ui.editor.property("running") is True and ui.editor.property("open") is True
    assert sum(1 for row in ui.view._sessions if row.get("id") == "born") == 1


def test_a_selection_in_a_new_chat_is_prepared_in_the_chat_just_saved(app, qtbot):  # noqa: F811
    ui = app()
    new_chat(ui)
    photo = attach(ui, qtbot)
    ui.editor.openPhoto(photo)
    qtbot.waitUntil(ui.find("imageEditorPage").isVisible)
    ui.editor.selectTool("select")
    assert ui.editor.addStroke([[20, 20], [120, 90], [200, 140]], 30.0, 1.0)
    ui.editor.setText("un laptop di vetro")
    ui.editor.submit()
    assert "image_edit.prepare" not in ui.methods()
    _, answer, _ = created(ui)
    answer()
    method, params, _, _ = ui.last("image_edit.prepare")
    assert params["session_id"] == "born" and params["source"] == photo["id"] and params["tool"] == "select"
    assert ui.methods().count("session.create") == 1 and "run.start" not in ui.methods()


def test_when_the_chat_is_not_saved_nothing_starts_and_the_photo_stays(app, qtbot):  # noqa: F811
    ui = app()
    new_chat(ui)
    photo = attach(ui, qtbot)
    ui.editor.openPhoto(photo)
    qtbot.waitUntil(ui.find("imageEditorPage").isVisible)
    ui.editor.setText("più luce")
    ui.editor.submit()
    _, _, failed = created(ui)
    failed({"code": "INTERNAL", "message": "database is locked"})
    assert "run.start" not in ui.methods() and ui.view.sessionId == ""
    assert ui.editor.property("open") is True and ui.editor.property("busy") is False
    error = ui.editor.property("error")
    assert error["text"].startswith("La chat non è stata creata, quindi la modifica non è partita e non costa "
                                    "niente: la foto resta nel campo di testo.")
    assert error["retry"] is False
    qtbot.waitUntil(ui.find("imageEditorError").isVisible)
    assert ui.view.draft_image_ids() == [photo["id"]]
    assert [row["id"] for row in ui.view._draft_images[NEW]] == [photo["id"]]
    # Later it can be tried again: a new request to save the chat.
    ui.editor.dismissError()
    ui.editor.submit()
    assert ui.methods().count("session.create") == 2


def test_without_the_service_the_new_chat_is_not_asked_for(app, qtbot):  # noqa: F811
    ui = app()
    new_chat(ui)
    photo = attach(ui, qtbot)
    ui.editor.openPhoto(photo)
    qtbot.waitUntil(ui.find("imageEditorPage").isVisible)
    ui.editor.setText("più luce")
    ui.view._connected_value = False
    ui.editor.submit()
    assert "session.create" not in ui.methods() and "run.start" not in ui.methods()
    assert ui.editor.property("busy") is False and ui.view.draft_image_ids() == [photo["id"]]
    assert ui.editor.property("error")["text"].startswith("Kira non può creare la chat adesso")


def test_a_new_chat_on_another_provider_has_no_edit_button(app, qtbot):  # noqa: F811
    ui = app()
    new_chat(ui, backend="openrouter", model="openai/gpt-5")
    photo = attach(ui, qtbot)
    assert ui.editor.property("chatEditable") is False
    assert not ui.find("editPhoto_" + photo["id"]).isVisible()
    assert evaluate(ui.find("removeImage_" + photo["id"]), "visible") is True
