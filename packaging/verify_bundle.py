"""Runs inside the bundled Windows Python; see verify_wine.sh."""

import importlib
import sys
import traceback


def imports():
    failures = 0
    for name in ("ssl", "ctypes", "numpy", "yaml", "pyclipper",
                 "cv2", "onnxruntime", "shiboken6", "PySide6.QtCore", "PySide6.QtGui",
                 "PySide6.QtWidgets", "PySide6.QtSvg",
                 "py_mini_racer", "requests", "forge_master.discord"):
        try:
            module = importlib.import_module(name)
            print(f"  {name:20} {getattr(module, '__version__', 'ok')}")
        except Exception as error:
            failures += 1
            print(f"  {name:20} FAILED {type(error).__name__}: {error}")
    return failures


def battles():
    """The battle engine starts, and finds how far a small account gets."""
    from forge_master.game.arena import Fighter, odds

    strong, weak = (Fighter(scale * 1e6, scale * 1e7, False, {}, "Virtual Sword") for scale in (3, 1))
    assert odds(strong, [weak])[0] > 0.9 and odds(weak, [strong])[0] < 0.1
    from forge_master.game.advisor import Stopped, advise

    account = {
        "damage": 3e7, "health": 2.7e8, "ranged": True, "stats": {"lifesteal": 20.0}, "weapon": None,
        "weaponDamage": 0.0, "skills": [], "moveSpeed": 0.0, "nthAttack": 0.0, "mount": None,
        "rolls": [{"piece": "Ring", "stat": "lifesteal", "value": 10.0, "fixed": False}],
        "most": {"lifesteal": 20.0}, "quality": 0.5,
    }
    try:
        advise(account, stopped=lambda: True)
    except Stopped:  # only once the first battles have been fought
        print("  fought")
        return 0
    return 1


def memory():
    from forge_master import memory

    memory.spare_the_player_error_boxes()
    used = memory.use()
    print(used)
    if not used.own or not 0 < used.left <= used.most or "python.exe" not in used.biggest:
        return "the use of memory cannot be read"


def ocr(image, report=None):
    import cv2
    from forge_master.vision.ocr import OcrEngine

    lines = [line.text for line in OcrEngine().read(cv2.imread(image))]
    text = f"  {len(lines)} lines: {lines}"
    if report:
        open(report, "w", encoding="utf-8").write(text)
    else:
        print(ascii(text)[1:-1])
    return 0 if len(lines) > 5 else 1


def window(target):
    """Opens the app exactly as its own entry point does, takes a picture and quits."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from forge_master.ui.app import run

    execute, state = QApplication.exec, {"ok": False}

    def finish():
        shown = [w for w in QApplication.topLevelWidgets() if w.isVisible()]
        print(f"  platform {QApplication.platformName()}, windows {[w.windowTitle() for w in shown]}")
        state["ok"] = bool(shown) and shown[0].grab().save(target)
        QApplication.quit()

    def patched(*_):
        QTimer.singleShot(4000, finish)
        return execute()

    QApplication.exec = patched
    run()
    return 0 if state["ok"] else 1


if __name__ == "__main__":
    try:
        sys.exit(globals()[sys.argv[1]](*sys.argv[2:]))
    except Exception:
        traceback.print_exc()
        sys.exit(1)
