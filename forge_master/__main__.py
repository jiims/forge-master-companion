from __future__ import annotations

import sys
import time
from typing import Any

SELFTEST_FLAG = "--selftest"


def main() -> int:
    if SELFTEST_FLAG in sys.argv[1:]:
        return selftest()

    from forge_master.ui.app import run

    return run()


def selftest() -> int:
    from forge_master.paths import PROFILE_PATH, REPORTS_DIRECTORY

    report: list[str] = []
    status = 0
    engine: Any = None

    try:
        from forge_master.domain.stats import StatCatalog

        report.append(f"substat catalog : {len(StatCatalog.load())} entries")

        from forge_master.vision.ocr import OcrEngine

        engine = OcrEngine()
        started = time.perf_counter()
        engine.warm_up()
        report.append(f"ocr engine      : ready in {_since(started)}")
    except Exception as error:
        report.append(f"FAILED          : {type(error).__name__}: {error}")
        status = 1

    try:
        from forge_master.device.tools import locate_adb

        report.append(f"adb             : {locate_adb()}")
    except Exception as error:
        report.append(f"adb             : not found ({error})")
    else:
        report += _time_one_look(engine)

    report.append(f"settings        : {PROFILE_PATH}")

    text = "\n".join(report)
    print(text)
    try:
        (REPORTS_DIRECTORY / "selftest.log").write_text(text, encoding="utf-8")
    except OSError:
        pass
    return status


def _time_one_look(engine: Any) -> list[str]:
    """What one look at the screen costs on this phone.

    The loop is made of these, and on a slow phone the screenshot alone is most of a cycle — so
    this is the first thing to check when the bot feels sluggish.
    """
    from forge_master.device.adb import AdbClient, DeviceError

    try:
        client = AdbClient()
        device = client.ensure_device()
        started = time.perf_counter()
        frame = client.screenshot()
        captured = _since(started)
    except DeviceError as error:
        return [f"device          : {error}"]

    report = [f"device          : {device.label}", f"screenshot      : {captured}"]
    if engine is None:
        return report

    from forge_master.domain.matching import StatMatcher
    from forge_master.domain.stats import StatCatalog
    from forge_master.vision.screen import ScreenReader

    reader = ScreenReader(engine, StatMatcher(StatCatalog.load()))
    started = time.perf_counter()
    reader.analyze(frame, read_text=False)
    report.append(f"colour glance   : {_since(started)}")

    started = time.perf_counter()
    observation = reader.analyze(frame)
    report.append(f"screen read     : {_since(started)} -> {observation.state.value}")
    return report


def _since(started: float) -> str:
    return f"{(time.perf_counter() - started) * 1000:.0f} ms"


if __name__ == "__main__":
    sys.exit(main())
