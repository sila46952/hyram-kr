# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path, PurePosixPath

build_dir = Path(SPECPATH)
project_dir = build_dir.parents[1] / 'hyram-master'
release_name = 'HyRAM-KF-Windows-x64'
source_dir = project_dir / 'src'
gui_dir = project_dir / 'gui' / 'src'
gui_package = gui_dir / 'hyramgui'

datas = [
    (str(gui_package / 'ui'), 'hyramgui/ui'),
    (str(gui_package / 'assets'), 'hyramgui/assets'),
    (str(gui_package / 'assets' / 'logo'), 'assets/logo'),
    (str(gui_package / 'hygu' / 'ui'), 'hyramgui/hygu/ui'),
    (str(gui_package / 'hygu' / 'resources'), 'hyramgui/hygu/resources'),
    (str(gui_package / 'i18n'), 'hyramgui/i18n'),
    (str(source_dir / 'hyram' / 'rc_wall' / '*.py'), 'hyram/rc_wall'),
]
for filename in ('COPYING.txt', 'COPYRIGHT.txt', 'THIRD-PARTY-LICENSES.txt'):
    datas.append((str(project_dir / filename), 'licenses/HyRAM-KF'))

analysis = Analysis(
    [str(build_dir / 'launch.py')],
    pathex=[str(source_dir), str(gui_dir)],
    datas=datas,
    hiddenimports=['multiprocessing.spawn', 'PySide6.QtSvg'],
    hooksconfig={'matplotlib': {'backends': ['Agg']}},
    excludes=['IPython', 'jupyter', 'pytest', 'PyQt5', 'PyQt6', 'PySide2', 'tkinter'],
)

# The GUI uses Qt Quick and Qt.labs.qmlmodels. Keep the required modules and
# remove unused Qt add-ons, consistent with the upstream Windows template.
excluded_qt_addons = (
    'qt3d', 'qtcharts', 'qtcoap', 'qtdatavisualization', 'qtgraphs', 'qtlottie',
    'qtmqtt', 'qtnetworkauthorization', 'qtquick3d', 'qtquicktimeline',
    'qtvirtualkeyboard', 'qtsensors', 'qtwebchannel', 'qtwebengine', 'qtwebsockets',
)


def usable_bundle_entry(entry):
    path = PurePosixPath(entry[0].replace('\\', '/'))
    if path.parts[0] != 'PySide6':
        return True
    if any(part in {'qmltooling', 'translations', 'platforminputcontexts'} for part in path.parts):
        return False
    if 'qml' in path.parts:
        qml = path.parts[path.parts.index('qml') + 1:]
        if qml[:1] == ('Qt',):
            return qml[:3] == ('Qt', 'labs', 'qmlmodels')
        if qml[:1] not in {('QtCore',), ('QtQml',), ('QtQuick',), ('QtTest',)}:
            return False
        return not any(p in {'Timeline', 'VirtualKeyboard', 'Scene3D'} for p in qml)
    normalized = path.name.casefold().replace('qt6', 'qt', 1)
    return not normalized.startswith(excluded_qt_addons)


analysis.binaries = [entry for entry in analysis.binaries if usable_bundle_entry(entry)]
analysis.datas = [entry for entry in analysis.datas if usable_bundle_entry(entry)]

archive = PYZ(analysis.pure)
exe = EXE(
    archive,
    analysis.scripts,
    [],
    exclude_binaries=True,
    name=release_name,
    console=False,
    upx=False,
    icon=str(gui_package / 'assets' / 'logo' / 'icon.ico'),
    version=str(build_dir / 'version_info.txt'),
)
COLLECT(
    exe,
    analysis.binaries,
    analysis.datas,
    upx=False,
    name=release_name,
)
