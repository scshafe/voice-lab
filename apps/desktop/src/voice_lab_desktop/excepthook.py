"""An unexpected error, shown instead of leaving a screen stuck (review #155, Q5).

@canonical excepthook -- the app's completion callbacks (``tasks.TaskRunner``) re-raise an error
of a type they do not expect, and so do Qt slots. With no hook, such an error left the studio
in "saving" with no message until a relaunch, and a frozen app shows no traceback.
``install_exception_hook`` puts a ``sys.excepthook`` in front of the one before it: it reports
the error (``AppModel.report_unexpected``: a toast, and the studio made usable again), then
hands it on unchanged, so the traceback is still printed (and pytest-qt still fails a test on
it). ``KeyboardInterrupt`` and ``SystemExit`` are only handed on.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from types import TracebackType

type Report = Callable[[BaseException], None]


def install_exception_hook(report: Report) -> Callable[[], None]:
    """Report every unexpected error through ``report`` before the previous hook sees it;
    return the function that puts the previous hook back."""
    previous = sys.excepthook

    def hook(
        kind: type[BaseException], value: BaseException, traceback: TracebackType | None
    ) -> None:
        try:
            if isinstance(value, Exception):
                report(value)
        except Exception as failure:  # noqa: BLE001 - the report must never hide the error
            print(f"voice-lab-desktop: reporting an error failed: {failure!r}", file=sys.stderr)
        finally:
            previous(kind, value, traceback)

    sys.excepthook = hook

    def uninstall() -> None:
        if sys.excepthook is hook:
            sys.excepthook = previous

    return uninstall
