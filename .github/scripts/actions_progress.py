from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path
    from typing import Dict, Tuple

NANOSECONDS_PER_SECOND = 1_000_000_000
STAGE_LABELS = {
    "initialize": "进程初始化",
    "credentials": "凭据准备",
    "community": "米游社任务",
    "community-query": "米游社任务 / 查询任务状态",
    "community-posts": "米游社任务 / 获取与筛选帖子",
    "community-execute": "米游社任务 / 执行社区任务",
    "games": "游戏签到",
    "web": "网页活动",
    "telegram": "Telegram 推送",
}


def render_progress(
    path: Path, started: int, finished: int, *, interrupted: bool
) -> str:
    """
    Render safe stage timings after the child process has stopped.

    Args:
        path (Path): Private file containing stage events.
        started (int): Monotonic time in nanoseconds before launching the process.
        finished (int): Monotonic time in nanoseconds after the process stops.
        interrupted (bool): Whether the process timed out or exited abnormally.

    Returns:
        str: Markdown containing only known stage labels and elapsed times.
    """
    active: Dict[str, int] = {}
    elapsed: Dict[str, int] = defaultdict(int)
    failed = None
    for stage, event, timestamp in _events(path, started, finished):
        if event == "start":
            active.setdefault(stage, started if stage == "initialize" else timestamp)
            failed = None
        elif stage in active:
            elapsed[stage] += timestamp - active.pop(stage)
            if event == "error" and failed is None:
                failed = stage

    lines = [f"总耗时 {(finished - started) // NANOSECONDS_PER_SECOND} 秒"]
    if interrupted:
        stage = next(reversed(active), failed)
        position = STAGE_LABELS[stage] if stage is not None else "阶段未知"
        if stage is not None and stage in active:
            seconds = (finished - active[stage]) // NANOSECONDS_PER_SECOND
            position += f"（本次进入后 {seconds} 秒）"
        lines.extend(["", f"中断位置 · {position}"])

    for stage, timestamp in active.items():
        elapsed[stage] += finished - timestamp
    if elapsed:
        lines.extend(["", "| 阶段 | 耗时 |", "| --- | ---: |"])
        lines.extend(
            f"| {label} | {elapsed[stage] // NANOSECONDS_PER_SECOND} 秒 |"
            for stage, label in STAGE_LABELS.items()
            if stage in elapsed
        )
    return "\n".join(lines)


def _events(path: Path, started: int, finished: int) -> Iterator[Tuple[str, str, int]]:
    last = started
    try:
        with path.open(encoding="ascii", errors="replace") as progress:
            for line in progress:
                fields = line.split()
                if not line.endswith("\n") or len(fields) != 3:
                    continue
                timestamp, event, stage = fields
                if (
                    stage not in STAGE_LABELS
                    or event not in {"start", "end", "error"}
                    or not timestamp.isdecimal()
                    or len(timestamp) > 20
                ):
                    continue
                current = int(timestamp)
                if last <= current <= finished:
                    last = current
                    yield stage, event, current
    except OSError:
        return
