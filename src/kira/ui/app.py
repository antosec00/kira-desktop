"""Desktop entry point; resources resolve from the installed package."""

import sys
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QEvent, QSize, QStandardPaths, Qt, QTimer, QUrl
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication, QIcon, QImage, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import QApplication
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickImageProvider, QQuickWindow
from PySide6.QtQuickControls2 import QQuickStyle

from kira import __version__
from kira.domain import ui_instance
from kira.domain.paths import Paths
from kira.ui.appearance import Appearance
from kira.ui.attachments import AttachmentInputs
from kira.ui.file_browser import FileBrowser
from kira.ui.browser_frames import BrowserFrames
from kira.ui.context_controller import ContextController
from kira.ui.controller import Workspace
from kira.ui.graphics import configure_graphics
from kira.ui.i18n import Localization
from kira.ui.icon import ICON_FILE, icon_frame, write_ico
from kira.ui.knowledge_controller import KnowledgeController
from kira.ui.soul_controller import SoulController
from kira.ui.local_network import LocalOnlyNetworkFactory
from kira.ui.markdown import MarkdownRenderer
from kira.ui.metrics import MetricsPresenter
from kira.ui.qml_cache import qml_disk_cache
from kira.ui.research_controller import ResearchController
from kira.ui.single_instance import InstanceServer
from kira.ui.autostart import Autostart
from kira.ui.tray import TrayIcon, tray_available
from kira.ui.tray_icons import TrayImageProvider
from kira.ui.feedback import Feedback
from kira.ui.image_editor import ImageEditor
from kira.ui.updates import Updates


# One stateless factory serves every engine; the engine does not own it.
NETWORK_FACTORY = LocalOnlyNetworkFactory()


class MascotImageProvider(QQuickImageProvider):
    """Smooth-scaled mascot textures matching physical screen pixels without GPU mipmap blur."""

    def __init__(self, path: Path, *, portrait: bool = False) -> None:
        super().__init__(QQuickImageProvider.ImageType.Image)
        self._source = QImage(str(path))
        if portrait and not self._source.isNull():
            # Antialias once at source resolution, including on the Qt software backend.
            face = QImage(self._source.size(), QImage.Format.Format_ARGB32_Premultiplied)
            face.fill(Qt.GlobalColor.transparent)
            with QPainter(face) as painter:
                painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                mask = QPainterPath()
                mask.addEllipse(0, 0, face.width(), face.height())
                painter.setClipPath(mask)
                painter.drawImage(0, 0, self._source)
            self._source = face
        self._cache: dict[tuple[int, int], QImage] = {}

    def requestImage(self, _id: str, _size: QSize, requested_size: QSize) -> QImage:
        if self._source.isNull():
            return QImage()
        w = requested_size.width() if requested_size.width() > 0 else 128
        h = requested_size.height() if requested_size.height() > 0 else 128
        key = (w, h)
        cached = self._cache.get(key)
        if cached is not None:
            return cached
        scaled = self._source.scaled(
            w,
            h,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        if len(self._cache) >= 32:
            self._cache.clear()
        self._cache[key] = scaled
        return scaled


def _build_windows_ico(png_path: Path) -> Path | None:
    """Kira's .ico in the cache folder, written once, for a window without an installed icon."""
    cache_root = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.CacheLocation)
    # The name changes with the picture, so an icon saved from an older picture is not reused.
    target = (Path(cache_root) if cache_root else png_path.parent) / "kira-icon-hd.ico"
    if target.is_file():
        return target
    try:
        write_ico(png_path, target)
        return target
    except (OSError, ValueError, RuntimeError):
        return None


def _app_icon() -> QIcon:
    assets = Path(__file__).parent / "assets"
    ico_path = assets / "kira.ico"
    png_path = assets / ICON_FILE
    icon = QIcon()
    if sys.platform == "win32" and ico_path.is_file():
        icon.addFile(str(ico_path))
    source = QImage(str(png_path))
    if not source.isNull():
        for dim in (16, 20, 24, 32, 40, 48, 64, 128, 256):
            icon.addPixmap(QPixmap.fromImage(icon_frame(source, dim)))
        return icon
    return QIcon(str(png_path))


def _apply_window_icon(window: QQuickWindow) -> None:
    app = QGuiApplication.instance()
    if isinstance(app, QGuiApplication):
        window.setIcon(app.windowIcon())
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        assets = Path(__file__).parent / "assets"
        ico_candidates = [
            assets / "kira.ico",
            Path(sys.executable).resolve().parents[2] / "kira.ico",
        ]
        ico_file = next((p for p in ico_candidates if p.is_file()), None)
        if ico_file is None:
            ico_file = _build_windows_ico(assets / ICON_FILE)
        if ico_file is None:
            return
        hwnd = int(window.winId())
        if not hwnd:
            return
        user32 = ctypes.windll.user32
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x00000010
        WM_SETICON = 0x0080
        h_small = user32.LoadImageW(None, str(ico_file), IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
        h_big = user32.LoadImageW(None, str(ico_file), IMAGE_ICON, 256, 256, LR_LOADFROMFILE)
        if not h_big:
            h_big = user32.LoadImageW(None, str(ico_file), IMAGE_ICON, 48, 48, LR_LOADFROMFILE)
        if h_small:
            user32.SendMessageW(wintypes.HWND(hwnd), WM_SETICON, 0, h_small)
            user32.SetClassLongPtrW(wintypes.HWND(hwnd), -34, h_small)
        if h_big:
            user32.SendMessageW(wintypes.HWND(hwnd), WM_SETICON, 1, h_big)
            user32.SetClassLongPtrW(wintypes.HWND(hwnd), -14, h_big)
    except Exception:
        pass


def create_engine(workspace: Workspace) -> QQmlApplicationEngine:
    # QtQuick.Text uses the application's default font, rather than inheriting
    # ApplicationWindow.font as Controls do. Set both to the intended family.
    app = QGuiApplication.instance()
    if isinstance(app, QGuiApplication):
        if sys.platform == "darwin":
            font = QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont)
        else:
            font = QFont("Noto Sans", 10)
            font.setStyleHint(QFont.StyleHint.SansSerif)
        app.setFont(font)
        if app.windowIcon().isNull():
            app.setWindowIcon(_app_icon())
    directory = Path(__file__).parent / "qml"
    assets = Path(__file__).parent / "assets"
    with qml_disk_cache(directory, "Kira Desktop"):
        engine = QQmlApplicationEngine()
        # Displayed content never contacts a host by being displayed.
        engine.setNetworkAccessManagerFactory(NETWORK_FACTORY)
        engine.addImageProvider("kira-mascot", MascotImageProvider(assets / "kira-mascot.png"))
        engine.addImageProvider("kira-face", MascotImageProvider(assets / "kira-face.png", portrait=True))
        engine.addImageProvider("kira-tray", TrayImageProvider())
        engine.addImageProvider("kira-browser", BrowserFrames(workspace.web.frames))
        engine.addImageProvider("kira-canvas", BrowserFrames(workspace.canvas.frames))
        localization = Localization(workspace, engine, engine)
        engine.rootContext().setContextProperty("localization", localization)
        appearance = Appearance(workspace, engine)
        localization.changed.connect(appearance.retranslate)
        engine.rootContext().setContextProperty("appearance", appearance)
        if isinstance(app, QGuiApplication):
            app.setFont(appearance.uiFont)
            appearance.changed.connect(lambda: app.setFont(appearance.uiFont))
        attachment_inputs = AttachmentInputs(workspace.paths.data, engine, workspace=workspace)
        localization.changed.connect(attachment_inputs.retranslate)
        engine.rootContext().setContextProperty("attachmentInputs", attachment_inputs)
        engine.rootContext().setContextProperty("fileBrowser", FileBrowser(workspace, engine))
        updates = Updates(workspace, engine)
        workspace.desktop.update_before_quit = updates.before_quit
        localization.changed.connect(updates.changed)
        engine.rootContext().setContextProperty("updates", updates)
        feedback = Feedback(workspace, engine)
        localization.changed.connect(feedback.changed)
        engine.rootContext().setContextProperty("feedback", feedback)
        image_editor = ImageEditor(workspace, engine)
        localization.changed.connect(image_editor.changed)
        localization.changed.connect(image_editor.versionsChanged)
        engine.addImageProvider("kira-image-editor", BrowserFrames(image_editor.frames))
        engine.rootContext().setContextProperty("imageEditor", image_editor)
        if isinstance(app, QGuiApplication):
            app.installEventFilter(attachment_inputs)
        engine.rootContext().setContextProperty("markdownRenderer", MarkdownRenderer(engine, appearance))
        engine.rootContext().setContextProperty("metricsPresenter", MetricsPresenter(engine))
        engine.rootContext().setContextProperty("workspace", workspace)
        engine.rootContext().setContextProperty("transcriptModel", workspace.transcript)
        engine.rootContext().setContextProperty("teams", workspace.teams)
        engine.rootContext().setContextProperty("inputs", workspace.inputs)
        engine.rootContext().setContextProperty("workbench", workspace.workbench)
        engine.rootContext().setContextProperty("assistant", workspace.assistant)
        engine.rootContext().setContextProperty("ambient", workspace.ambient)
        engine.rootContext().setContextProperty("desktop", workspace.desktop)
        engine.rootContext().setContextProperty("voice", workspace.voice)
        engine.rootContext().setContextProperty("audioPlayer", workspace.audio)
        engine.rootContext().setContextProperty("mentions", workspace.mentions)
        engine.rootContext().setContextProperty("directAccount", workspace.directAccount)
        engine.rootContext().setContextProperty("deepseekAccount", workspace.deepseekAccount)
        engine.rootContext().setContextProperty("googleAccount", workspace.googleAccount)
        engine.rootContext().setContextProperty("openaiApiAccount", workspace.openaiApiAccount)
        engine.rootContext().setContextProperty("openrouterAccount", workspace.openrouterAccount)
        engine.rootContext().setContextProperty("kiraCloudAccount", workspace.kiraCloudAccount)
        engine.rootContext().setContextProperty("endpointAccount", workspace.endpointAccount)
        engine.rootContext().setContextProperty("claudeApiAccount", workspace.claudeApiAccount)
        engine.rootContext().setContextProperty("kiraLocal", workspace.kiraLocal)
        engine.rootContext().setContextProperty("providerChoice", workspace.providerChoice)
        engine.rootContext().setContextProperty("mcpServers", workspace.mcpServers)
        engine.rootContext().setContextProperty("canvas", workspace.canvas)
        engine.rootContext().setContextProperty("accountUsage", workspace.accountUsage)
        engine.rootContext().setContextProperty("providerSwitch", workspace.providerSwitch)
        engine.rootContext().setContextProperty("chatContext", ContextController(workspace, engine))
        engine.rootContext().setContextProperty("knowledge", KnowledgeController(workspace, engine))
        workspace._soul_controller = SoulController(workspace, engine)
        engine.rootContext().setContextProperty("souls", workspace._soul_controller)
        engine.rootContext().setContextProperty("projectResearch", ResearchController(workspace, engine))
        engine.rootContext().setContextProperty("teamMessagesModel", workspace.teams.messages)
        engine.rootContext().setContextProperty("teamActivityModel", workspace.teams.activity)
        engine.rootContext().setContextProperty("teamEvidenceModel", workspace.teams.evidence)
        engine.rootContext().setContextProperty("teamMembersModel", workspace.teams.memberModel)
        engine.rootContext().setContextProperty("teamListModel", workspace.teams.teamListModel)
        engine.rootContext().setContextProperty("teamStepsModel", workspace.teams.stepModel)
        engine.rootContext().setContextProperty("teamApprovalsModel", workspace.teams.approvalModel)
        engine.rootContext().setContextProperty("teamRecipientModel", workspace.teams.recipientModel)
        engine.load(QUrl.fromLocalFile(str(directory / "Main.qml")))
        for root in engine.rootObjects():
            if isinstance(root, QQuickWindow):
                _apply_window_icon(root)
                if sys.platform == "win32":
                    from kira.ui.windows_caption import WindowCaption
                    WindowCaption(root, appearance)
    return engine


def show_launch_splash(workspace: Workspace) -> QQmlApplicationEngine | None:
    """A still picture of Kira while the main interface is being built."""
    engine = QQmlApplicationEngine()
    assets = Path(__file__).parent / "assets"
    engine.addImageProvider("kira-mascot", MascotImageProvider(assets / "kira-mascot.png"))
    engine.rootContext().setContextProperty("appearance", Appearance(workspace, engine))
    directory = Path(__file__).parent / "qml"
    # The first QML load of the process fixes the cache location for all of them.
    with qml_disk_cache(directory, "Kira Desktop"):
        engine.load(QUrl.fromLocalFile(str(directory / "KiraSplash.qml")))
    roots = engine.rootObjects()
    if not roots:
        engine.deleteLater()
        return None
    if isinstance(roots[0], QQuickWindow):
        _apply_window_icon(roots[0])
    roots[0].setProperty("version", __version__)
    for _ in range(3):
        QCoreApplication.processEvents()
    return engine


def close_launch_splash(splash: QQmlApplicationEngine | None, main_engine: QQmlApplicationEngine) -> None:
    """Hand over to the main window once it has drawn its first frame."""
    if splash is None:
        return
    closed = False

    def close() -> None:
        nonlocal closed
        if closed:
            return
        closed = True
        for root in splash.rootObjects():
            if isinstance(root, QQuickWindow):
                root.close()
        splash.deleteLater()

    windows = main_engine.rootObjects()
    if windows and isinstance(windows[0], QQuickWindow):
        windows[0].frameSwapped.connect(close)
        QTimer.singleShot(4000, close)
    else:
        close()


#: How long a Kira started with the computer waits for the panel that shows its icon.
TRAY_WAIT_SECONDS = 20.0


def main(*, spotlight: bool = False, background: bool = False) -> int:
    paths = Paths.from_env()
    # One window per profile: a later start shows the open one and ends here.
    if ui_instance.request(paths, ui_instance.SPOTLIGHT if spotlight else ui_instance.SHOW) == ui_instance.ANSWER_OK:
        return 0
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Kira.Desktop")
        except Exception:
            pass
    configure_graphics()
    QQuickStyle.setStyle("Basic")
    # A QApplication, not only a QGuiApplication: the icon next to the clock and its menu are widgets.
    app = QApplication(sys.argv)
    app.setApplicationName("Kira Desktop")
    app.setOrganizationName("Kira")
    app.setApplicationVersion(__version__)
    app.setDesktopFileName("kira-desktop")
    app.setWindowIcon(_app_icon())
    workspace = Workspace(paths)
    desktop = workspace.desktop
    autostart = Autostart.for_this_installation()
    autostart.refresh()
    # Started at sign-in, the panel with the icons may still be on its way.
    desktop.configure(tray_available=tray_available(TRAY_WAIT_SECONDS if background else 0.0),
                      start_hidden=background, autostart=autostart)
    # Closing the window never ends the application by itself: the window hides
    # next to the clock, or "Quit Kira" stops the service first and then exits.
    app.setQuitOnLastWindowClosed(False)
    desktop.set_exit(QCoreApplication.exit)
    instance = InstanceServer(desktop.handle_command, app)
    instance.listen(paths)
    if spotlight:
        workspace.ambient.openSpotlight()
    # Before the interface loads, so the loading screen is opaque from its first frame.
    workspace.beginStartupScreen()
    splash = None if spotlight or desktop.startHidden else show_launch_splash(workspace)
    engine = create_engine(workspace)
    close_launch_splash(splash, engine)
    if not engine.rootObjects():
        instance.close()
        return 1
    root = engine.rootObjects()[0]
    if isinstance(root, QQuickWindow):
        desktop.attach_window(root)
    tray = TrayIcon(desktop) if desktop.trayAvailable else None
    if tray is not None:
        tray.show()
    QTimer.singleShot(0, workspace.start)
    updates = engine.rootContext().contextProperty("updates")
    if isinstance(updates, Updates):
        updates.startAutomaticChecks()
    result = app.exec()
    if tray is not None:
        tray.close()
    instance.close()
    workspace.close()
    engine.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
