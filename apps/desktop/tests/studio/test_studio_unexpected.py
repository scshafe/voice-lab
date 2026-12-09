"""An unexpected error never leaves the studio stuck (review #155, Q5; ``excepthook``).

A save whose worker raises an error of a type no callback expects is re-raised on the GUI
thread. The app's exception hook reports it (a toast) and makes the studio usable again: back
to review with the take still there, never stuck in "saving". The hook then hands the error
on, so the traceback is still printed (here, pytest-qt captures it)."""

from __future__ import annotations

import sys
from typing import Any

import pytest
from conftest import Window
from studio_fakes import StudioRecorder
from voice_lab_desktop.excepthook import install_exception_hook

from .conftest import wait_phase
from .test_studio_quality import record_take


def test_a_save_that_fails_unexpectedly_returns_to_review(
    qtbot: Any,
    studio_window: Window,
    recorder: StudioRecorder,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, studio = studio_window.model, studio_window.model.studio
    record_take(qtbot, studio_window, recorder)
    toasts: list[tuple[str, str]] = []
    app.toast.connect(lambda text, tone: toasts.append((text, tone)))

    def broken(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("a bug in saving")

    monkeypatch.setattr(studio.client, "save_take", broken)
    with qtbot.capture_exceptions() as captured:
        uninstall = install_exception_hook(app.report_unexpected)
        try:
            studio.save()
            wait_phase(qtbot, studio, "review")
        finally:
            uninstall()
    assert [type(error).__name__ for _, error, _ in captured] == ["RuntimeError"]
    assert toasts == [
        (
            "Something went wrong: RuntimeError: a bug in saving. "
            "What was saved before it is kept.",
            "danger",
        )
    ]
    assert studio.statusText.startswith("Not saved · Save again, Retake or Discard")
    # The take is still under review: Save works again once the fault is gone.
    monkeypatch.undo()
    studio.save()
    wait_phase(qtbot, studio, "ready")


def test_the_hook_reports_then_hands_on_and_puts_the_previous_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[str] = []
    reported: list[BaseException] = []
    monkeypatch.setattr(sys, "excepthook", lambda kind, value, tb: seen.append(kind.__name__))
    previous = sys.excepthook
    uninstall = install_exception_hook(reported.append)
    error = ValueError("x")
    sys.excepthook(ValueError, error, None)
    sys.excepthook(KeyboardInterrupt, KeyboardInterrupt(), None)
    assert reported == [error] and seen == ["ValueError", "KeyboardInterrupt"]

    def failing(_error: BaseException) -> None:
        raise OSError("the report failed")

    uninstall()
    assert sys.excepthook is previous
    uninstall = install_exception_hook(failing)
    sys.excepthook(ValueError, error, None)  # a failing report never hides the error
    assert seen[-1] == "ValueError"
    uninstall()
    assert sys.excepthook is previous


def test_recover_leaves_a_studio_at_rest_alone(studio_window: Window) -> None:
    studio = studio_window.model.studio
    phase = studio.phase
    studio.recover(RuntimeError("late"))
    assert studio.phase == phase
