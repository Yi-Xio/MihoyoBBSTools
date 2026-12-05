from __future__ import annotations

import json
import os
import runpy
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, cast

import httpx
import pytest
import yaml

import config
import main
import main_multi
import os_cloudgames

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Dict, List

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
SOURCE = SCRIPTS.parents[1]
ACCOUNT_TEMPLATE = SOURCE / "config" / "config.yaml.example"
BOT_TOKEN = "123:fixture-private-token"
FIXTURE_UID = "647928451"
PRIVATE_MARKERS = (
    FIXTURE_UID,
    BOT_TOKEN,
    "fixture-cookie",
    "fixture-stoken",
    "fixture-mid",
    "fixture-private-alias",
    "fixture-raw-",
)


@pytest.fixture
def account_config() -> Dict[str, object]:
    """
    Build a complete fixture without enabled network tasks.

    Returns:
        Dict[str, object]: A configuration that can run offline.
    """
    result = yaml.safe_load(ACCOUNT_TEMPLATE.read_text(encoding="utf-8"))
    result["mihoyobbs"]["enable"] = False
    result["games"]["cn"]["enable"] = False
    result["account"]["cookie"] = "token=fixture-cookie"
    return cast("Dict[str, object]", result)


@pytest.fixture
def workflow() -> Dict[str, object]:
    """
    Load the actual workflow for tests of its public outputs.

    Returns:
        Dict[str, object]: Values parsed from the checked-in workflow.
    """
    path = SCRIPTS.parent / "workflows" / "checkin.yml"
    return cast("Dict[str, object]", yaml.safe_load(path.read_text(encoding="utf-8")))


def _run_step(
    workflow: Dict[str, object], job: str, step: str, project: Path, **env: str
) -> subprocess.CompletedProcess[str]:
    jobs = cast("Dict[str, Dict[str, List[Dict[str, str]]]]", workflow["jobs"])
    script = next(
        item["run"] for item in jobs[job]["steps"] if item.get("name") == step
    )
    script = script.replace(".venv/bin/python", shlex.quote(sys.executable))
    return subprocess.run(
        ["bash", "-eo", "pipefail", "-c", script],
        cwd=project,
        env={
            **os.environ,
            **env,
            "GITHUB_ACTIONS": "true",
            "PYTHONDONTWRITEBYTECODE": "1",
        },
        capture_output=True,
        text=True,
        check=False,
    )


def _copy_scripts(project: Path) -> Path:
    scripts = project / ".github" / "scripts"
    shutil.copytree(SCRIPTS, scripts, ignore=shutil.ignore_patterns("__pycache__"))
    return scripts


@pytest.mark.parametrize("secret", ["[]", '{"alias":"fixture-private"}', "[bad-secret"])
def test_invalid_matrix_inputs_have_safe_errors(
    workflow: Dict[str, object], tmp_path: Path, secret: str
) -> None:
    """
    Reject a malformed or empty Secret before starting any account Job.
    """
    output = tmp_path / "matrix"
    process = _run_step(
        workflow,
        "build-matrix",
        "生成账号矩阵",
        SOURCE,
        MIHOYO_ACCOUNTS=secret,
        GITHUB_OUTPUT=str(output),
    )
    assert process.returncode == 1
    assert process.stdout == ""
    assert process.stderr == "MIHOYO_ACCOUNTS 须为包含 1 至 256 项的 JSON 数组。\n"
    assert not output.exists()


def test_matrix_jobs_use_the_native_telegram_flow(
    workflow: Dict[str, object], tmp_path: Path, account_config: Dict[str, object]
) -> None:
    """
    Report community timings and send native notifications for valid Jobs.
    """
    _copy_scripts(tmp_path)
    (tmp_path / "main.py").write_text(
        f"""
import json
import os
import runpy
import sys
from pathlib import Path
from urllib.parse import parse_qs

import httpx

sys.dont_write_bytecode = True
sys.path.insert(0, {str(SOURCE)!r})
import config
import mihoyobbs
import push

queries = 0

def send(request):
    global queries
    if request.url.path.endswith("/getUserMissionsState"):
        queries += 1
        remaining = 40 if queries < 3 else 0
        return httpx.Response(200, json={{"message": "OK", "retcode": 0, "data": {{
            "can_get_points": remaining, "already_received_points": 40 - remaining,
            "total_points": 100, "states": [],
        }}}})
    if request.url.path.endswith("/getForumPostList"):
        entries = [{{"post": {{"subject": str(index), "post_id": index}}}} for index in range(5)]
        return httpx.Response(200, json={{"data": {{"list": entries}}}})
    directory = Path(os.environ["AutoMihoyoBBS_config_path"])
    assert directory == Path(os.environ["AutoMihoyoBBS_push_path"])
    assert directory.stat().st_mode & 0o077 == 0
    assert (directory / "config.yaml").stat().st_mode & 0o077 == 0
    assert (directory / "push.ini").stat().st_mode & 0o077 == 0
    progress = Path(os.environ["MIHOYO_CHECKIN_PROGRESS"])
    assert progress.parent == directory
    assert progress.stat().st_mode & 0o077 == 0
    trace = progress.read_text()
    assert not any(marker in trace for marker in {PRIVATE_MARKERS!r})
    assert not {{"GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY", "MIHOYO_ACCOUNTS",
                 "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"}} & os.environ.keys()
    payload = parse_qs(request.content.decode())
    assert request.url.host == "api.telegram.org"
    assert request.url.path == "/bot123:fixture-private-token/sendMessage"
    assert payload["chat_id"] == ["456"]
    record = Path(__file__).with_name("received.json")
    with record.open("a", encoding="utf-8") as output:
        output.write(json.dumps([str(directory), config.config["account"]["cookie"],
                                 payload["text"][0]]) + "\\n")
    return httpx.Response(200, json={{"ok": True}})

with httpx.Client(transport=httpx.MockTransport(send)) as client:
    mihoyobbs.http = client
    mihoyobbs.wait = lambda: None
    mihoyobbs.random.choice = lambda posts: posts.pop(0)
    push.get_new_session = lambda: client
    print("fixture-raw-stdout", {FIXTURE_UID!r})
    print("fixture-raw-stderr", {FIXTURE_UID!r}, file=sys.stderr)
    runpy.run_path({str(SOURCE / "main.py")!r}, run_name="__main__")
""",
        encoding="utf-8",
    )
    accounts = json.dumps(
        [
            {
                "alias": "fixture-private-alias",
                "config": {
                    **account_config,
                    "account": {
                        "cookie": "token=fixture-cookie;ltoken=fixture;cookie_token=fixture",
                        "stuid": FIXTURE_UID,
                        "stoken": "v2_fixture-stoken",
                        "mid": "fixture-mid",
                    },
                    "mihoyobbs": {
                        "enable": True,
                        "checkin_list": [1],
                        "checkin": False,
                        "read": False,
                        "like": False,
                        "share": False,
                    },
                },
            },
            {"config": {"account": {"cookie": "fixture-invalid-account"}}},
            {
                "config": {
                    **account_config,
                    "account": {"cookie": "token=second-fixture-cookie"},
                    "enable": False,
                }
            },
        ]
    )
    output = tmp_path / "matrix"
    process = _run_step(
        workflow,
        "build-matrix",
        "生成账号矩阵",
        tmp_path,
        MIHOYO_ACCOUNTS=accounts,
        GITHUB_OUTPUT=str(output),
    )
    assert (process.returncode, process.stdout, process.stderr) == (0, "", "")
    matrix = output.read_text(encoding="utf-8")
    assert matrix == "accounts=[1, 2, 3]\n"

    expected = {
        1: (0, "completed", "执行结束"),
        2: (1, "config-error", "未执行（配置无效）"),
        3: (0, "completed", "执行结束"),
    }
    for index in json.loads(matrix.split("=", 1)[1]):
        exit_code, status, label = expected[index]
        output = tmp_path / f"status-{index}"
        summary = tmp_path / f"summary-{index}"
        process = _run_step(
            workflow,
            "account",
            "执行上游签到和推送",
            tmp_path,
            ACCOUNT_INDEX=str(index),
            MIHOYO_ACCOUNTS=accounts,
            TELEGRAM_BOT_TOKEN=f"  {BOT_TOKEN}\r\n",
            TELEGRAM_CHAT_ID="456",
            GITHUB_OUTPUT=str(output),
            GITHUB_STEP_SUMMARY=str(summary),
        )
        assert (process.returncode, process.stdout, process.stderr) == (
            exit_code,
            "",
            "",
        )
        progress = _read_progress(output, status)
        outcome = "failure" if exit_code else "success"
        _assert_summary(workflow, summary, status, outcome, label, progress)
        published = summary.read_text(encoding="utf-8")
        assert not any(marker in published for marker in PRIVATE_MARKERS)
        if index == 1:
            for stage in ("查询任务状态", "获取与筛选帖子", "执行社区任务"):
                assert progress.count(f"| 米游社任务 / {stage} |") == 1
            assert "| Telegram 推送 |" in progress
            assert "游戏签到" not in progress
            assert "网页活动" not in progress

    received = (tmp_path / "received.json").read_text(encoding="utf-8").splitlines()
    first, second = map(json.loads, received)
    assert "token=fixture-cookie" in first[1].strip(";").split(";")
    assert first[2].startswith("「米游社签到」执行成功!\r\n")
    assert "今天已经获得 40 个米游币" in first[2]
    assert second[1:] == [
        "token=second-fixture-cookie",
        "「米游社签到」执行失败!\r\nConfig 未启用！",
    ]
    assert first[0] != second[0]
    assert all(not Path(directory).exists() for directory in (first[0], second[0]))


def _read_progress(output: Path, status: str) -> str:
    data = output.read_text(encoding="utf-8")
    assert not any(marker in data for marker in PRIVATE_MARKERS)
    header, _, block = data.partition("\n")
    assert header == f"status={status}"
    if block:
        assert block.startswith("progress<<CHECKIN_PROGRESS\n")
        assert block.endswith("\nCHECKIN_PROGRESS\n")
    return block.removeprefix("progress<<CHECKIN_PROGRESS\n").removesuffix(
        "\nCHECKIN_PROGRESS\n"
    )


def _assert_summary(
    workflow: Dict[str, object],
    summary: Path,
    status: str,
    outcome: str,
    expected: str,
    progress: str = "",
) -> None:
    process = _run_step(
        workflow,
        "account",
        "发布摘要",
        SOURCE,
        ACCOUNT_STATUS=status,
        ACCOUNT_OUTCOME=outcome,
        ACCOUNT_PROGRESS=progress,
        GITHUB_STEP_SUMMARY=str(summary),
    )
    assert (process.returncode, process.stdout, process.stderr) == (0, "", "")
    content = f"### 签到执行\n\n{expected}\n"
    if progress:
        content += f"\n{progress}\n"
    assert summary.read_text(encoding="utf-8") == content


@pytest.mark.parametrize(
    ("child_code", "status", "summary", "position"),
    [
        (
            'with record_stage("community"), record_stage("community-posts"):\n'
            "    time.sleep(60)",
            "timed-out",
            "执行超时",
            "米游社任务 / 获取与筛选帖子",
        ),
        (
            'with record_stage("telegram"):\n    time.sleep(60)',
            "timed-out",
            "执行超时",
            "Telegram 推送",
        ),
        (
            "raise RuntimeError('fixture exception')",
            "process-error",
            "进程异常",
            "阶段未知",
        ),
        (
            'with record_stage("community"), record_stage("community-query"):\n'
            "    raise RuntimeError('fixture exception')",
            "process-error",
            "进程异常",
            "米游社任务 / 查询任务状态",
        ),
    ],
)
def test_failing_job_publishes_safe_execution_status(
    monkeypatch: pytest.MonkeyPatch,
    capfd: pytest.CaptureFixture[str],
    workflow: Dict[str, object],
    tmp_path: Path,
    account_config: Dict[str, object],
    child_code: str,
    status: str,
    summary: str,
    position: str,
) -> None:
    """
    Kill a hanging process, remove its private directory, and publish its status.
    """
    scripts = _copy_scripts(tmp_path)
    marker = tmp_path / "started"
    (tmp_path / "main.py").write_text(
        f"import os, sys, time\nfrom pathlib import Path\n"
        f"sys.dont_write_bytecode = True\n"
        f"sys.path.insert(0, {str(SOURCE)!r})\n"
        f"from checkin_progress import record_stage\n"
        f"Path({str(marker)!r}).write_text(os.environ['AutoMihoyoBBS_config_path'])\n"
        f"print({FIXTURE_UID!r}, flush=True)\n{child_code}\n",
        encoding="utf-8",
    )
    output = tmp_path / "status"
    script = scripts / "actions_account.py"
    monkeypatch.syspath_prepend(str(scripts))
    monkeypatch.setattr(sys, "argv", [str(script), "1"])
    monkeypatch.setenv("MIHOYO_ACCOUNTS", json.dumps([{"config": account_config}]))
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", BOT_TOKEN)
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "456")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))

    run = subprocess.run

    def run_with_short_timeout(
        args: List[str],
        *,
        cwd: Path,
        env: Dict[str, str],
        stdin: int,
        stdout: int,
        stderr: int,
        timeout: int,
        check: bool,
    ) -> subprocess.CompletedProcess[bytes]:
        assert timeout == 240
        return run(
            args,
            cwd=cwd,
            env=env,
            stdin=stdin,
            stdout=stdout,
            stderr=stderr,
            timeout=2,
            check=check,
        )

    with monkeypatch.context() as process:
        process.setattr(subprocess, "run", run_with_short_timeout)
        with pytest.raises(SystemExit) as result:
            runpy.run_path(str(script), run_name="__main__")

    assert result.value.code == 1
    assert capfd.readouterr() == ("", "")
    directory = Path(marker.read_text(encoding="utf-8"))
    assert not directory.exists()
    progress = _read_progress(output, status)
    assert f"中断位置 · {position}" in progress
    if status == "timed-out":
        assert f"| {position} |" in progress
        assert "本次进入后" in progress
    _assert_summary(
        workflow, tmp_path / "summary", status, "failure", summary, progress
    )


def test_summary_aggregates_stage_times_and_ignores_invalid_records(
    tmp_path: Path,
) -> None:
    """
    Accumulate repeated work while discarding extra fields and partial records.
    """
    events = tmp_path / "progress.log"
    events.write_text(
        "10000000000 start community\n"
        "11000000000 start community-query\n"
        "12300000000 end community-query\n"
        f"13000000000 start {FIXTURE_UID}\n"
        f"14000000000 start telegram {FIXTURE_UID}\n"
        "15000000000 start community-query\n"
        "16900000000 end community-query\n"
        "17000000000 start community-posts\n"
        "19000000000 end community",
        encoding="ascii",
    )
    report = runpy.run_path(str(SCRIPTS / "actions_progress.py"))["render_progress"]
    render = cast("Callable[..., str]", report)
    summary = render(events, 10_000_000_000, 20_000_000_000, interrupted=True)
    assert summary == (
        "总耗时 10 秒\n\n"
        "中断位置 · 米游社任务 / 获取与筛选帖子（本次进入后 3 秒）\n\n"
        "| 阶段 | 耗时 |\n"
        "| --- | ---: |\n"
        "| 米游社任务 | 10 秒 |\n"
        "| 米游社任务 / 查询任务状态 | 3 秒 |\n"
        "| 米游社任务 / 获取与筛选帖子 | 3 秒 |"
    )


@pytest.mark.parametrize(
    ("secret", "chat_id", "index"),
    [
        ('[{"config":{"account":{"cookie":"fixture-private"}}}]', "456", 1),
        ("[]", "456", 1),
        ('[{"config":{"enable":true,"version":15,"account":{}}}]', "-456", 1),
        ('[{"config":{"enable":true,"version":15,"account":{}}}]', "456", 2),
    ],
)
def test_invalid_job_input_fails_before_running_upstream(
    workflow: Dict[str, object], tmp_path: Path, secret: str, chat_id: str, index: int
) -> None:
    """
    Report a bad account or Telegram configuration without exposing its contents.
    """
    _copy_scripts(tmp_path)
    output = tmp_path / "status"
    process = _run_step(
        workflow,
        "account",
        "执行上游签到和推送",
        tmp_path,
        ACCOUNT_INDEX=str(index),
        MIHOYO_ACCOUNTS=secret,
        TELEGRAM_BOT_TOKEN=BOT_TOKEN,
        TELEGRAM_CHAT_ID=chat_id,
        GITHUB_OUTPUT=str(output),
    )
    assert (process.returncode, process.stdout, process.stderr) == (1, "", "")
    assert output.read_text(encoding="utf-8") == "status=config-error\n"
    _assert_summary(
        workflow, tmp_path / "summary", "config-error", "failure", "未执行（配置无效）"
    )


def test_preparation_failure_has_a_public_summary(
    workflow: Dict[str, object], tmp_path: Path
) -> None:
    """
    Publish a fixed result even when the Python execution step was skipped.
    """
    _assert_summary(
        workflow, tmp_path / "summary", "", "skipped", "未执行（环境准备失败）"
    )


def test_overseas_cloud_client_sends_string_headers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Keep the upstream cloud game client's HTTP header regression covered.
    """
    requests: List[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "retcode": 0,
                "data": {
                    "free_time": {"send_freetime": 5, "free_time": 65},
                    "play_card": {"short_msg": "无"},
                    "coin": {"coin_num": 10},
                },
            },
        )

    main.clear_push_message()
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        monkeypatch.setattr(os_cloudgames, "get_new_session", lambda: client)
        os_cloudgames.CloudGenshin("fixture-token", "en-us").sign_account()

    assert "签到成功，已获得 5 分钟免费时长" in main.drain_push_message()
    assert len(requests) == 1
    assert requests[0].headers["x-rpc-client_type"] == "3"
    assert requests[0].headers["x-rpc-channel_id"] == "1"


def test_existing_entry_points_use_local_yaml(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    account_config: Dict[str, object],
) -> None:
    """Keep the upstream single and multi-account YAML entry points working."""
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    configuration = yaml.safe_dump(account_config)
    (tmp_path / "config.yaml").write_text(configuration)
    (tmp_path / "second.yaml").write_text(configuration)
    monkeypatch.setattr(config, "path", str(tmp_path))
    monkeypatch.setattr(config, "config_Path", str(tmp_path / "config.yaml"))
    monkeypatch.setattr(config, "config_prefix", "")
    monkeypatch.setattr(main_multi.time, "sleep", lambda _seconds: None)

    assert main.main() == (0, "")
    status, message = main_multi.main_multi(autorun=True)
    assert status == 0
    assert "成功2个" in message


def test_actions_entry_requires_an_opt_in(monkeypatch: pytest.MonkeyPatch) -> None:
    """Require explicit approval for the upstream entry point under Actions."""
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.delenv("MIHOYO_ACTIONS_CHECKIN", raising=False)
    with pytest.raises(SystemExit):
        main.check_github_actions()

    monkeypatch.setenv("MIHOYO_ACTIONS_CHECKIN", "1")
    main.check_github_actions()
