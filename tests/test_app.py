import os
import sys

import pytest
from PySide6.QtWidgets import QApplication

from conftest import wait
from matcontrol import app as app_module
from matcontrol.config import Config
from matcontrol.window import MainWindow


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)


def test_second_launch_opens_the_running_popup(qapp, tmp_path):
    name = f"matcontrol-test-{os.getpid()}"
    assert not app_module.notify_running_instance(name)  # nothing runs yet
    window = MainWindow(Config(tmp_path / "c.json"), [], [], popup=False)
    server = app_module.serve(qapp, window, name)
    assert not window.isVisible()
    assert app_module.notify_running_instance(name)
    wait(300)
    assert window.isVisible()
    server.close()


def test_app_icon_is_pixmaps_without_a_theme_name(qapp):
    icon = app_module.app_icon()
    assert app_module.ICON_PATH.exists() and not icon.isNull()
    assert icon.name() == ""  # a name would make the tray look it up in a theme instead of using the pixmaps
    assert {s.width() for s in icon.availableSizes()} >= {16, 32, 48}
    assert not icon.pixmap(48, 48).isNull()
