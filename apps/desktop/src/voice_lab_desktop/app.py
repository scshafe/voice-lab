"""The app model: the account, the settings, the sidebar and the screens' models.

This is the app's composition root. It builds one model per screen over a shared
:class:`~voice_lab_desktop.viewmodel.AppContext` and hands them to QML as context
properties (``app``, ``status``, ``uploads``, ``measurement``, ``corpus``, ``journey``,
``practice``, ``referee``, ``player``, and ``approval``: Approve uploads to my PC, which Status,
Uploads and the studio offer; Record: prompts' model is ``app.studioModel``, the prompt
studio, or with ``prompts_mode = "sessions"`` phase 4c's ``app.promptsModel``). It
owns the sign-in (Pocket ID, PKCE, a loopback
redirect; ``auth.py``) and the settings (``config.py``), and it navigates: a screen's model is
activated when its screen is shown, which loads its data the first time, and deactivated when
another is (the measurement screen stops scanning the audio devices). Settings (⌘,; D-058,
the recording UX review's item 9) is a window of its own (``SettingsWindow.qml``), opened on
the pane last used (``settingsPane``, kept in ``<data dir>/window.json``), with corpus sync
(``setCorpusSync``) beside the server and Pocket ID. Signed in, with a catalog cached, the app
opens on Record → Prompts where you left off (D-058, item 7), in the window's last frame
(``windowGeometry``, kept by ``saveWindow`` as the window closes); the window is titled with
the prompt's id there, and with the screen's name elsewhere (``windowTitle``). The screens
list hides like Notes' sidebar (D-059: ``screensShown``, kept in ``window.json`` too).
"""

from __future__ import annotations

import json
import os
import threading
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Any, Final

import httpx
from PySide6.QtCore import Property, QEvent, QObject, Signal, Slot
from PySide6.QtQml import QQmlEngine

from . import __version__
from .auth import AuthError, Session, sign_in
from .capture.types import TakeRecorder
from .config import Config, ConfigError, save_settings
from .corpus.client import CorpusClient
from .corpus.files import private_dir
from .measurement.controller import Controller
from .measurement.devices import AudioBackend
from .measurement.levels import LevelReader
from .measurement.store import SessionStore
from .playback import AudioOutput, Player
from .prompted.store import PromptedStore
from .screens.approval import ApprovalModel
from .screens.corpus import CorpusModel
from .screens.journey import JourneyModel
from .screens.practice import PracticeModel
from .screens.prompts import PromptsModel, default_recorder
from .screens.referee import RefereeModel
from .screens.status import StatusModel
from .screens.studio import StudioModel
from .screens.uploads import UploadsModel
from .tablemodel import RoleRows
from .tasks import Tasks
from .tokens import KeyringStore, NoKeychainError, TokenStore, jwt_claims
from .viewmodel import AppContext, ViewModel, qproperty

#: The sidebar, in order: (key, section, label, icon).
SCREENS: Final = (
    ("status", "Lab", "Status", "user"),
    ("uploads", "Lab", "Uploads", "inbox"),
    ("prompts", "Record", "Prompts", "waveform"),
    ("measurement", "Record", "Measurement", "chart"),
    ("corpus", "Corpus", "Corpus", "archive"),
    ("journey", "Analysis", "Journey", "clock"),
    ("practice", "Analysis", "Practice", "tag"),
    ("referee", "Referee", "Referee", "check"),
)
SCREEN_KEYS: Final = tuple(key for key, *_ in SCREENS)
SCREEN_TITLES: Final = {key: label for key, _section, label, _icon in SCREENS}
SIDEBAR_ROLES: Final = ("key", "section", "text", "iconName", "count", "status")
#: The Settings window's panes, in order; the first is where it opens the first time.
SETTINGS_PANES: Final = ("general", "uploads", "recording")
#: Under the data dir: what the windows keep between runs (the Settings pane).
WINDOW_FILE: Final = "window.json"


class QuitGuard(QObject):
    """Quit (⌘Q, the Dock's Quit) asks ``AppModel.mayClose`` first. QApplication quits
    without closing QML windows, so Main.qml's ``onClosing`` alone would never see it; this
    filter, on the application, holds the quit while the question is open (``closeApproved``
    then closes the window, and the last window closed quits)."""

    def __init__(self, model: AppModel) -> None:
        super().__init__()
        self._model = model

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802 (Qt name)
        if event.type() == QEvent.Type.Quit and not self._model.mayClose():
            event.ignore()
            return True
        return super().eventFilter(watched, event)


class AppModel(ViewModel):
    #: The window may close now (the studio's unsaved trim edit was saved or discarded).
    closeApproved = Signal()
    #: ⌘, (or Status → Settings…): the Settings window comes forward.
    settingsRequested = Signal()
    paneChanged = Signal()
    accountChanged = Signal()
    settingsChanged = Signal()
    navigationChanged = Signal()
    # Its own signal: re-reading the sidebar on every navigation would reset the list's
    # model, and SuiSidebarList then mislabels a section header (PHASE-4-LOG.md).
    sidebarChanged = Signal()

    signedIn = qproperty(bool, "signedIn", accountChanged)
    account = qproperty(str, "account", accountChanged)
    authBusy = qproperty(bool, "authBusy", accountChanged)
    configured = qproperty(bool, "configured", settingsChanged)
    server = qproperty(str, "server", settingsChanged)
    issuer = qproperty(str, "issuer", settingsChanged)
    clientId = qproperty(str, "clientId", settingsChanged)
    distanceCm = qproperty(int, "distanceCm", settingsChanged)
    corpusSync = qproperty(bool, "corpusSync", settingsChanged)
    settingsPane = qproperty(str, "settingsPane", paneChanged)
    #: The window's last frame: {x, y, width, height, maximized}, or {} (D-058, item 7).
    windowGeometry = qproperty("QVariantMap", "windowGeometry", paneChanged)
    #: The screens list is docked (D-059: hidden, it comes back over the content while the
    #: pointer rests at the window's top-left); kept for the next start.
    screensShown = qproperty(bool, "screensShown", paneChanged)
    screenTitle = qproperty(str, "screenTitle", navigationChanged)
    settingsSource = qproperty(str, "settingsSource", settingsChanged)
    lockedSettings = qproperty("QVariantList", "lockedSettings", settingsChanged)
    version = qproperty(str, "version", settingsChanged)
    screen = qproperty(str, "screen", navigationChanged)
    screenIndex = qproperty(int, "screenIndex", navigationChanged)
    sidebar = qproperty("QVariantList", "sidebar", sidebarChanged)

    def _get_sidebar_model(self) -> RoleRows:
        return self._sidebar_rows

    # What SuiSidebarList shows: rows changed in place, never a new model (see above).
    sidebarModel = Property(QObject, _get_sidebar_model, constant=True)

    def _get_prompts_model(self) -> PromptsModel:
        return self.prompts

    # Record: prompts' model (PromptsScreen.qml reads it through the app).
    promptsModel = Property(QObject, _get_prompts_model, constant=True)

    def _get_studio_model(self) -> StudioModel | None:
        return self.studio

    # The prompt studio's model (StudioScreen.qml); null with prompts_mode = "sessions".
    studioModel = Property(QObject, _get_studio_model, constant=True)

    def _get_prompts_mode(self) -> str:
        return self._prompts_mode

    # What Record → Prompts shows this run: "studio" or "sessions" (config.prompts_mode).
    promptsMode = Property(str, _get_prompts_mode, constant=True)

    def __init__(
        self,
        config: Config,
        tokens: TokenStore,
        *,
        http: httpx.Client,
        tasks: Tasks | None = None,
        output: AudioOutput | None = None,
        open_browser: Callable[[str], object] = webbrowser.open,
        open_url: Callable[[str], object] | None = None,
        fixed_port: bool = False,
        measurement_backend: AudioBackend | None = None,
        level_reader: LevelReader | None = None,
        recorder_factory: Callable[[], TakeRecorder] | None = None,
        start_screen: str | None = None,
        corpus_factory: Callable[[AppContext], CorpusClient] | None = None,
    ) -> None:
        """``measurement_backend`` and ``level_reader`` stand in for PortAudio and the
        platform's level readers (tests, ``--smoke``); by default they are made the first time
        the measurement screen is shown. ``recorder_factory`` makes Record: prompts' recorder
        (default: the capture worker). ``start_screen`` opens on that screen.
        ``corpus_factory`` makes the prompt studio's corpus client (default: the app's, over
        ``<data dir>/corpus`` and the configured server)."""
        tasks = tasks or Tasks()
        session = Session(config, tokens, http)
        context = AppContext(config, session, http, tasks, open_url=open_url or open_browser)
        if output is not None:
            context.player = Player(tasks, context.fetch_audio, output)
        super().__init__(context, {})
        self.open_browser = open_browser
        self.fixed_port = fixed_port
        self._cancel_sign_in = threading.Event()
        self.spool = SessionStore(config.measurement_dir)
        self.prompted = PromptedStore(config.data_dir)
        self.status = StatusModel(context, self.spool, self.prompted)
        self.uploads = UploadsModel(context, self.spool, self.prompted)
        # Approve uploads to my PC (D-021): one model, offered by Status, Uploads and the
        # studio's status line; a new approval sends what waits at once.
        self.approval = ApprovalModel(context)
        self.prompts = PromptsModel(
            context, recorder_factory=recorder_factory or default_recorder, store=self.prompted
        )
        # QML reads it through a property (promptsModel): a parentless QObject handed to QML
        # that way is JavaScript-owned, and QML's garbage collector would delete it under the
        # running screen. The app owns it.
        QQmlEngine.setObjectOwnership(self.prompts, QQmlEngine.ObjectOwnership.CppOwnership)
        # Record → Prompts: the prompt studio over the corpus client, unless this machine's
        # settings keep phase 4c's session flow (prompts_mode = "sessions").
        self._prompts_mode = config.prompts_mode
        self.studio: StudioModel | None = None
        if config.prompts_mode == "studio":
            client = (corpus_factory or CorpusClient.from_context)(context)
            self.studio = StudioModel(
                context, client, recorder_factory=recorder_factory or default_recorder
            )
            QQmlEngine.setObjectOwnership(self.studio, QQmlEngine.ObjectOwnership.CppOwnership)
        record: ViewModel = self.studio if self.studio is not None else self.prompts
        self.measurement = Controller(
            context,
            self.spool,
            (lambda: measurement_backend) if measurement_backend else _portaudio_backend,
            (lambda: level_reader) if level_reader else _platform_level_reader,
            on_saved=self._measurement_saved,
        )
        self.corpus = CorpusModel(context)
        self.journey = JourneyModel(context, self.open_corpus_with_query)
        self.practice = PracticeModel(context, self.open_corpus_with_query)
        self.referee = RefereeModel(context)
        self.models: dict[str, ViewModel] = {
            "status": self.status,
            "uploads": self.uploads,
            "prompts": record,
            "measurement": self.measurement,
            "corpus": self.corpus,
            "journey": self.journey,
            "practice": self.practice,
            "referee": self.referee,
        }
        for model in (*self.models.values(), self.approval):
            model.toast.connect(self.toast)
        self.approval.approved.connect(self._uploads_approved)
        self.uploads.spoolChanged.connect(self.status.refresh_spool)
        self.uploads.spoolChanged.connect(self._refresh_sidebar)
        self.measurement.sessionChanged.connect(self._refresh_sidebar)
        self.prompts.transportChanged.connect(self._refresh_sidebar)
        self.prompts.packaged.connect(self._prompted_packaged)
        if self.studio is not None:
            self.studio.transportChanged.connect(self._refresh_sidebar)
        context.signInRequired.connect(self._signed_out_elsewhere)
        start = start_screen or self._start_screen(config, session)
        if start not in SCREEN_KEYS:
            raise ValueError(f"no screen {start!r}")
        self._v.update(
            signedIn=session.signed_in,
            account=self._account_label(),
            authBusy=False,
            screen=start,
            screenIndex=SCREEN_KEYS.index(start),
            screenTitle=SCREEN_TITLES[start],
            sidebar=[],
            version=__version__,
            settingsPane=self._load_pane(),
            screensShown=self._read_window().get("screens") is not False,
            windowGeometry=self._load_window(),
        )
        self._apply_config(config)
        self._sidebar_rows = RoleRows(SIDEBAR_ROLES, self)
        self._refresh_sidebar()

    @property
    def player(self) -> Player:
        return self.context.player

    @property
    def session(self) -> Session:
        return self.context.session

    # -- lifecycle --------------------------------------------------------------------------

    def start(self) -> None:
        self.status.refresh_spool()
        if self.studio is not None:
            self.studio.start()
        self._activate(self._v["screen"])

    def report_unexpected(self, error: BaseException) -> None:
        """An error no screen expected (``excepthook``): say so, and make the studio usable
        again if it was left busy. Work saved before it is kept."""
        self.toast.emit(
            f"Something went wrong: {type(error).__name__}: {error}. "
            "What was saved before it is kept.",
            "danger",
        )
        if self.studio is not None:
            self.studio.recover(error)

    def shutdown(self) -> None:
        self._cancel_sign_in.set()
        self.player.shutdown()
        self.referee.shutdown()
        self.prompts.shutdown()
        if self.studio is not None:
            self.studio.shutdown()
        self.measurement.shutdown()
        self.context.tasks.close()

    # -- navigation -------------------------------------------------------------------------

    @Slot(int)
    def navigateIndex(self, index: int) -> None:  # noqa: N802 (QML name)
        if 0 <= index < len(SCREEN_KEYS):
            self.navigate(SCREEN_KEYS[index])

    @Slot(str)
    def navigate(self, key: str) -> None:
        if key not in SCREEN_KEYS:
            return
        previous = self._v["screen"]
        if previous == "prompts" and key != previous and self.studio is not None:
            # A trim edit not saved in the studio is asked about before the screen changes.
            self.studio.take_review.guard(lambda: self._navigate(key))
            return
        self._navigate(key)

    @Slot(result=bool)
    def mayClose(self) -> bool:  # noqa: N802 (QML name)
        """Whether the window may close now. With an unsaved trim edit in the studio, the
        operator is asked first (Save trim, Discard edit, Cancel): ``False``, and
        ``closeApproved`` follows an answer that lets it close; Cancel keeps the app open."""
        if self.studio is None or not self.studio.take_review.trim_at_risk():
            return True
        if self._v["screen"] != "prompts":
            self._navigate("prompts")  # the question is the studio's
        self.studio.take_review.guard(self.closeApproved.emit)
        return False

    def _navigate(self, key: str) -> None:
        previous = self._v["screen"]
        self._set(
            self.navigationChanged,
            screen=key,
            screenIndex=SCREEN_KEYS.index(key),
            screenTitle=SCREEN_TITLES[key],
        )
        if previous != key:
            deactivate = getattr(self.models[previous], "deactivate", None)
            if deactivate is not None:
                deactivate()
        self._activate(key)

    def _activate(self, key: str) -> None:
        self.approval.refresh()  # a screen shown says whether uploads wait for an approval
        model = self.models[key]
        activate = getattr(model, "activate", None)
        if activate is not None:
            activate()

    def open_corpus_with_query(self, query: str) -> None:
        """Journey and Practice click-throughs: the Corpus filtered to one song."""
        self.corpus.show_query(query)
        self.navigate("corpus")

    def _measurement_saved(self) -> None:
        """A measurement session was saved: Uploads shows it, and sends it when signed in."""
        self.uploads.refresh()
        if self.session.signed_in and self.context.config.configured:
            self.uploads.uploadAll()

    @Slot()
    def _uploads_approved(self) -> None:
        """A new home-host approval stands: Uploads says so, the studio's corpus client syncs
        now, and the sessions that wait are sent (when signed in)."""
        self.uploads.check_readiness()
        self.uploads.refresh()
        if self.studio is not None:
            self.studio.syncNow()
        if self.uploads.pending_count and self.session.signed_in and self.context.config.configured:
            self.uploads.uploadAll()

    @Slot()
    def _prompted_packaged(self) -> None:
        """A prompted session became a package: Uploads shows it (and sends it when
        prompted uploads are on, D-042)."""
        self.uploads.refresh()
        config = self.context.config
        if config.prompted_uploads and self.session.signed_in and config.configured:
            self.uploads.uploadAll()

    @Slot()
    def _refresh_sidebar(self) -> None:
        pending = self.uploads.pending_count
        failed = self.uploads.failed_count
        # A session in progress keeps running on another screen: its entry shows it.
        recording = bool(self.measurement.inSession)
        taking = self.studio.recording if self.studio is not None else self.prompts.recording
        rows = []
        for key, section, text, icon in SCREENS:
            entry: dict[str, Any] = {"key": key, "section": section, "text": text, "iconName": icon}
            entry["count"] = pending if key == "uploads" and pending else -1
            if key == "uploads" and failed:
                entry["status"] = "failing"
            elif (key == "measurement" and recording) or (key == "prompts" and taking):
                entry["status"] = "held"
            else:
                entry["status"] = "none"
            rows.append(entry)
        self._set(self.sidebarChanged, sidebar=rows)
        self._sidebar_rows.update(rows)

    # -- account ----------------------------------------------------------------------------

    def _account_label(self) -> str:
        tokens = self.session.tokens
        if tokens is None:
            return ""
        try:
            claims = jwt_claims(tokens.id_token)
        except (ValueError, UnicodeDecodeError):
            return "signed in"
        return str(claims.get("email") or claims.get("preferred_username") or "signed in")

    @Slot()
    def signIn(self) -> None:  # noqa: N802 (QML name)
        if self._v["authBusy"]:
            return
        try:
            self.context.config.require_server()
            self.context.config.require_issuer()
        except ConfigError as exc:
            self.toast.emit(f"Sign-in needs the settings: {exc}", "warn")
            return
        self._cancel_sign_in.clear()
        self._set(self.accountChanged, authBusy=True)
        config, http = self.context.config, self.context.http

        def work() -> Any:
            if isinstance(self.session.store, KeyringStore):
                KeyringStore.check_backend()
            return sign_in(
                config,
                http,
                self.open_browser,
                fixed_port=self.fixed_port,
                cancelled=self._cancel_sign_in,
            )

        def done(tokens: Any, error: BaseException | None) -> None:
            self._set(self.accountChanged, authBusy=False)
            if error is not None:
                if isinstance(error, (AuthError, NoKeychainError, httpx.HTTPError, ConfigError)):
                    self.toast.emit(f"Sign-in failed: {error}", "danger")
                    return
                raise error
            try:
                self.session.adopt(tokens)
            except NoKeychainError as exc:
                self.toast.emit(str(exc), "danger")
                return
            self._set(self.accountChanged, signedIn=True, account=self._account_label())
            self.toast.emit("Signed in.", "ok")
            self.status.refresh()
            self._activate(self._v["screen"])

        self.context.tasks.submit(work, done)

    @Slot()
    def cancelSignIn(self) -> None:  # noqa: N802
        self._cancel_sign_in.set()

    @Slot()
    def signOut(self) -> None:  # noqa: N802
        self.player.stop()
        self.session.sign_out()
        self._set(self.accountChanged, signedIn=False, account="")
        for model in self.models.values():
            forget = getattr(model, "forget", None)
            if forget is not None:
                forget()

    @Slot(str)
    def _signed_out_elsewhere(self, _reason: str) -> None:
        self._set(self.accountChanged, signedIn=self.session.signed_in)
        if not self.session.signed_in:
            self._set(self.accountChanged, account="")

    # -- settings ---------------------------------------------------------------------------

    def _apply_config(self, config: Config) -> None:
        self._set(
            self.settingsChanged,
            configured=config.configured,
            server=config.server_url,
            issuer=config.issuer,
            clientId=config.client_id,
            distanceCm=config.distance_cm,
            corpusSync=config.corpus_sync,
            settingsSource=config.source,
            lockedSettings=list(config.env_keys),
        )

    @Slot(str, str, str, int, result=bool)
    def saveSettings(  # noqa: N802
        self, server: str, issuer: str, client_id: str, distance_cm: int = -1
    ) -> bool:
        """The Settings dialog's Save; ``distance_cm`` -1 leaves the mouth distance as it is
        (the measurement chain's; the measurement screen shows it)."""
        config = self.context.config
        wanted: dict[str, Any] = {
            "server_url": server.strip(),
            "issuer": issuer.strip(),
            "client_id": client_id.strip(),
        }
        if distance_cm != -1:
            wanted["distance_cm"] = int(distance_cm)
        changes = {k: v for k, v in wanted.items() if k not in config.env_keys}
        try:
            saved = save_settings(config, changes)
        except ConfigError as exc:
            self.toast.emit(f"Settings not saved: {exc}", "danger")
            return False
        identity_changed = (saved.issuer, saved.client_id) != (config.issuer, config.client_id)
        if identity_changed and self.session.signed_in:
            self.signOut()
        if isinstance(self.session.store, KeyringStore):
            self.session.store = KeyringStore(saved.issuer, saved.client_id)
        self.context.set_config(saved)
        self._apply_config(saved)
        for model in self.models.values():
            forget = getattr(model, "forget", None)
            if forget is not None:
                forget()
        self.toast.emit("Settings saved.", "ok")
        self.status.refresh()
        return True

    # -- the Settings window (D-058, item 9) --------------------------------------------------

    @Slot()
    def openSettings(self) -> None:  # noqa: N802
        """⌘,: the Settings window, on the pane last used."""
        self.settingsRequested.emit()

    def _start_screen(self, config: Config, session: Session) -> str:
        """Where the app opens: Record → Prompts, where you left off, when signed in with a
        catalog cached (D-058, item 7); else the Corpus when signed in, else Status."""
        if not (config.configured and session.signed_in):
            return "status"
        if self.studio is not None and self.studio.client.pinned is not None:
            return "prompts"
        return "corpus"

    def _window_file(self) -> Path:
        return Path(self.context.config.data_dir) / WINDOW_FILE

    def _read_window(self) -> dict[str, Any]:
        try:
            data = json.loads(self._window_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _load_pane(self) -> str:
        pane = self._read_window().get("settings_pane")
        return pane if pane in SETTINGS_PANES else SETTINGS_PANES[0]

    def _load_window(self) -> dict[str, Any]:
        frame = self._read_window().get("frame")
        if not isinstance(frame, dict):
            return {}
        sizes = [frame.get(key) for key in ("x", "y", "width", "height")]
        numbers = [v for v in sizes if isinstance(v, int) and not isinstance(v, bool)]
        if len(numbers) != len(sizes):
            return {}
        x, y, width, height = numbers
        if width < 960 or height < 600:  # the window's minimum
            return {}
        return {
            "x": x,
            "y": y,
            "width": width,
            "height": height,
            "maximized": frame.get("maximized") is True,
        }

    @Slot(int, int, int, int, bool)
    def saveWindow(self, x: int, y: int, width: int, height: int, maximized: bool) -> None:  # noqa: N802
        """The window's frame as it closes, for the next start."""
        frame = {"x": x, "y": y, "width": width, "height": height, "maximized": bool(maximized)}
        self._write_window(frame=frame)

    @Slot(bool)
    def setScreensShown(self, shown: bool) -> None:  # noqa: N802
        """The screens list docked or hidden (its pin, View → Hide Screens List), and so at the
        next start."""
        if shown == self._v["screensShown"]:
            return
        self._set(self.paneChanged, screensShown=shown)
        self._write_window(screens=shown)

    @Slot()
    def toggleScreens(self) -> None:  # noqa: N802
        self.setScreensShown(not self._v["screensShown"])

    @Slot(str)
    def setSettingsPane(self, pane: str) -> None:  # noqa: N802
        """Show a pane, and open on it next time."""
        if pane not in SETTINGS_PANES or pane == self._v["settingsPane"]:
            return
        self._set(self.paneChanged, settingsPane=pane)
        self._write_window(settings_pane=pane)

    def _write_window(self, **changes: Any) -> None:
        path = self._window_file()
        try:
            data = {**self._read_window(), **changes}
            private_dir(path.parent)
            temporary = path.with_name(f".{path.name}.tmp")
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(data, stream)
            os.replace(temporary, path)
        except OSError as exc:
            self.toast.emit(f"The window's settings are not kept: {exc}", "warn")

    @Slot(bool)
    def setCorpusSync(self, enabled: bool) -> None:  # noqa: N802
        """Corpus sync on or off (``corpus_sync`` in the settings file): on, the studio's
        corpus client sends what waits at once."""
        config = self.context.config
        enabled = bool(enabled)
        if enabled == config.corpus_sync:
            return
        try:
            saved = save_settings(config, {"corpus_sync": enabled})
        except ConfigError as exc:
            self.toast.emit(f"Corpus sync not changed: {exc}", "danger")
            self._apply_config(config)
            return
        self.context.set_config(saved)
        self._apply_config(saved)
        if self.studio is not None:
            self.studio.syncNow()
        self.toast.emit("Takes go to the PC." if enabled else "Takes stay on this machine.", "ok")

    @Slot()
    def openReport(self) -> None:  # noqa: N802
        """The evidence report, in the browser: the web view renders it (A-02)."""
        try:
            server = self.context.config.require_server()
        except ConfigError as exc:
            self.toast.emit(str(exc), "warn")
            return
        self.context.open_url(f"{server}/view/report")


def keyring_store(config: Config) -> TokenStore:
    return KeyringStore(config.issuer, config.client_id)


def _portaudio_backend() -> AudioBackend:
    from .measurement.devices import PortAudioBackend

    return PortAudioBackend()


def _platform_level_reader() -> LevelReader:
    from .measurement.levels import PlatformLevelReader

    return PlatformLevelReader()


__all__ = ["SCREENS", "AppModel", "keyring_store"]
