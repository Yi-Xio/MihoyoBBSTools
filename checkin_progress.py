from __future__ import annotations

import os
from contextlib import contextmanager, suppress
from pathlib import Path
from time import monotonic_ns
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator
    from typing import Literal


@contextmanager
def record_stage(
    stage: Literal[
        "initialize",
        "credentials",
        "community",
        "community-query",
        "community-posts",
        "community-execute",
        "games",
        "web",
        "telegram",
    ],
) -> Iterator[None]:
    """
    Record timing events for a stage in the private Actions progress file.

    Args:
        stage (Literal): Fixed identifier for the work about to run.

    Yields:
        None: Control while the stage runs.
    """
    progress_file = os.environ.get("MIHOYO_CHECKIN_PROGRESS")
    if progress_file is None:
        yield
        return

    path = Path(progress_file)
    _write_event(path, stage, "start")
    try:
        yield
    except BaseException:
        _write_event(path, stage, "error")
        raise
    else:
        _write_event(path, stage, "end")


def _write_event(
    path: Path, stage: str, event: Literal["start", "end", "error"]
) -> None:
    with suppress(OSError), path.open("a", encoding="ascii") as output:
        output.write(f"{monotonic_ns()} {event} {stage}\n")
