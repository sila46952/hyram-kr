"""
Copyright 2015-2025 National Technology & Engineering Solutions of Sandia, LLC (NTESS).
Under the terms of Contract DE-NA0003525 with NTESS, the U.S. Government retains certain rights in this software.

You should have received a copy of the GNU General Public License along with HyRAM+.
If not, see https://www.gnu.org/licenses/.

"""
import multiprocessing
import os
import sys

from pathlib import Path

# Source launches must not mix this GUI with another editable installation.
# Spawned workers inherit the same source selection through PYTHONPATH.
if not getattr(sys, 'frozen', False):
    _project_root = Path(__file__).resolve().parents[3]
    _local_sources = [str(_project_root/'src'), str(_project_root/'gui'/'src')]
    if (_project_root/'src'/'hyram'/'phys'/'api.py').is_file():
        for _source in reversed(_local_sources):
            if _source in sys.path:
                sys.path.remove(_source)
            sys.path.insert(0, _source)
        _previous_paths = os.environ.get('PYTHONPATH', '').split(os.pathsep)
        os.environ['PYTHONPATH'] = os.pathsep.join(
            _local_sources + [p for p in _previous_paths if p and p not in _local_sources])

from PySide6.QtCore import QLocale, QTimer
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow, QSGRendererInterface

import logging
from hyramgui import app_settings
from hyramgui.hygu.models.fields import ChoiceField, IntField, StringField, NumField, NumListField, BoolField
from hyramgui.hygu.forms.fields import StringFormField, IntFormField, BoolFormField, NumFormField, NumListFormField, ChoiceFormField

from hyramgui.models.fields import LognormField, DistributionField
from hyramgui.forms.fields import LognormFormField, DistributionFormField




def _boot_log(message):
    """Write startup diagnostics even when the frozen GUI has no console."""
    try:
        candidates = []
        userprofile = os.environ.get("USERPROFILE")
        localappdata = os.environ.get("LOCALAPPDATA")
        log_name = f"{app_settings.DISPLAY_NAME}-boot.log"
        if userprofile:
            candidates.append(Path(userprofile) / "Desktop" / log_name)
        if localappdata:
            candidates.append(Path(localappdata) / log_name)
        for log_path in candidates:
            try:
                log_path.parent.mkdir(parents=True, exist_ok=True)
                with open(log_path, "a", encoding="utf-8") as handle:
                    handle.write(str(message) + "\n")
                break
            except Exception:
                continue
    except Exception:
        pass


"""
This file initializes the HyRAM+ GUI and backing data model.

Notes
-----
HyRAM-specific modules are imported below after logging is setup so the logging config can be centralized.

"""


def main():
    _boot_log("main() entered")
    os.environ.setdefault("QT_QUICK_BACKEND", "software")
    os.environ.setdefault("QT_OPENGL", "software")
    os.environ.setdefault("QSG_RHI_BACKEND", "software")
    os.environ.setdefault("QT_ANGLE_PLATFORM", "warp")
    try:
        QQuickWindow.setGraphicsApi(QSGRendererInterface.GraphicsApi.Software)
        _boot_log("Qt Quick graphics API forced to Software")
    except Exception as err:
        _boot_log(f"Could not force Qt Quick graphics API: {err}")

    app_settings.init()
    log = logging.getLogger(app_settings.APPNAME)
    log.info(f'Initializing {app_settings.APPNAME}...')
    from hyram.phys import api as loaded_phys
    from hyramgui.models import qra_analyses as loaded_qra
    log.info(f"Loaded physics: {loaded_phys.__file__}")
    log.info(f"Loaded QRA: {loaded_qra.__file__}")
    log.info(f"working dir: {app_settings.CWD_DIR}")
    log.info(f"data dir: {app_settings.DATA_DIR}")
    log.info(f"session dir: {app_settings.SESSION_DIR}")
    log.info(f'User set session dir? {app_settings.USER_SET_SESSION_DIR}')

    QLocale.setDefault(QLocale.system())

    from hyramgui.hygu.displays import QueueDisplay
    from hyramgui.forms.app import HyramAppForm

    _boot_log("creating HyramAppForm")
    app_form = HyramAppForm()
    _boot_log("created HyramAppForm")
    queue = QueueDisplay()
    app_form.set_queue(queue)
    app_form.analysisStarted.connect(queue.handle_new_analysis)

    if app_settings.IS_WINDOWS:
        icon_file = 'icon.ico'
        # support high DPI scaling on windows
        os.environ["QT_AUTO_SCREEN_SCALE_FACTOR"] = "1"
        os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "1"
        os.environ["QT_SCALE_FACTOR"] = "1"
    else:
        icon_file = 'icon.icns'

    _boot_log("creating QGuiApplication")
    app = QGuiApplication(sys.argv)
    app.setApplicationDisplayName(app_settings.DISPLAY_NAME)
    _boot_log("created QGuiApplication")
    icon_path = app_settings.CWD_DIR.joinpath('assets/logo/').joinpath(icon_file)
    app.setWindowIcon(QIcon(icon_path.as_posix()))

    _boot_log("creating QQmlApplicationEngine")
    engine = QQmlApplicationEngine()
    _boot_log("created QQmlApplicationEngine")
    ctx = engine.rootContext()
    app_form.set_app(app)

    # Create references to fields so they're not GC'd
    session_dir = StringFormField(param=app_form.db.session_dir)

    param_refs = {}
    class_pairs = {ChoiceField: ChoiceFormField,
                   NumField: NumFormField,
                   LognormField: LognormFormField,
                   DistributionField: DistributionFormField,
                   StringField: StringFormField,
                   NumListField: NumListFormField,
                   IntField: IntFormField,
                   BoolField: BoolFormField}
    for attr, value in app_form.db.__dict__.items():
        fc = class_pairs.get(type(value), None)
        if fc is not None:
            form_param = fc(param=value)
            param_refs[attr] = form_param
            qml_name = attr + "_c"
            ctx.setContextProperty(qml_name, form_param)

    ctx.setContextProperty("app_form", app_form)
    ctx.setContextProperty("queue", queue)
    ctx.setContextProperty("session_dir_c", session_dir)

    qml_file = Path(__file__).resolve().parent / "ui/main.qml"
    _boot_log(f"loading QML: {qml_file}")
    engine.load(qml_file)
    roots = engine.rootObjects()
    _boot_log(f"QML root object count: {len(roots)}")

    if not roots:
        _boot_log("QML load failed: no root objects")
        sys.exit(-1)

    _boot_log(f"Window title: {roots[0].property('title')}")
    for root in roots:
        try:
            root.setProperty("visible", True)
            root.setProperty("x", 40)
            root.setProperty("y", 40)
            root.setProperty("width", 1366)
            root.setProperty("height", 768)
            if hasattr(root, "show"):
                root.show()
            if hasattr(root, "raise_"):
                QTimer.singleShot(250, root.raise_)
            if hasattr(root, "requestActivate"):
                QTimer.singleShot(500, root.requestActivate)
            _boot_log("root window visibility/show requested")
        except Exception as err:
            _boot_log(f"root window show failed: {err}")

    _boot_log("entering Qt event loop")
    exit_code = app.exec()
    _boot_log(f"Qt event loop exited: {exit_code}")
    sys.exit(exit_code)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()

