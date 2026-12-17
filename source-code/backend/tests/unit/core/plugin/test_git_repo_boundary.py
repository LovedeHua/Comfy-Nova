"""插件仓库归属与 Git 超时的回归测试。

覆盖本次线上问题的两个根因：
1. 插件 .git 残缺时 Git 会向上借用父仓库，更新禁用插件实际 pull 了 ComfyUI 根仓库；
2. subprocess.run(timeout=...) 在 Windows 只结束直接子进程，孙进程占着管道导致超时失效、
   批量更新长时间看起来卡死。
"""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

_BACKEND_DIR = Path(__file__).resolve().parents[4]
_SOURCE_ROOT = _BACKEND_DIR.parent
for _path in (str(_BACKEND_DIR), str(_SOURCE_ROOT)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from backend.src.core.plugin.git_utils import GitUtils  # noqa: E402


def _git(*args: str, cwd: Path = None) -> str:
    """在临时测试仓库中执行 git，失败时带出 stderr 便于定位。"""
    completed = subprocess.run(
        ["git", *args],
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    if completed.returncode != 0:
        raise AssertionError(f"git {args} 失败: {completed.stderr}")
    return completed.stdout.strip()


def _init_repo_with_remote(base: Path, name: str):
    """创建带裸远端的工作仓库、克隆与初始提交，返回 (work, remote, clone)。"""
    remote = base / f"{name}.git"
    work = base / f"{name}_work"
    clone = base / f"{name}_clone"
    _git("init", "-q", "--bare", "-b", "main", str(remote))
    _git("clone", "-q", str(remote), str(work))
    for key, value in (("user.email", "test@example.com"), ("user.name", "test")):
        _git("config", key, value, cwd=work)
    (work / "main.py").write_text("v1", encoding="utf-8")
    _git("add", ".", cwd=work)
    _git("commit", "-qm", "c1", cwd=work)
    _git("push", "-q", "-u", "origin", "HEAD:main", cwd=work)
    _git("clone", "-q", str(remote), str(clone))
    for key, value in (("user.email", "test@example.com"), ("user.name", "test")):
        _git("config", key, value, cwd=clone)
    return work, remote, clone


def _make_utils() -> GitUtils:
    utils = GitUtils(git_path="git", timeout=15)
    # 测试只走本地裸仓库，禁掉镜像列表避免依赖用户设置。
    utils._get_git_mirror_priority_list = lambda: [None]
    return utils


def test_broken_disabled_plugin_git_never_pulls_parent_repo(tmp_path: Path):
    """残缺 .git 的禁用插件必须被拒绝，父仓库 HEAD 与工作区保持原样。"""
    work, _remote, clone = _init_repo_with_remote(tmp_path, "outer")
    outer = work
    # 让远端领先一个提交，重现“父仓库有更新可拉”的场景。
    (clone / "main.py").write_text("outer v2", encoding="utf-8")
    _git("commit", "-qam", "outer2", cwd=clone)
    _git("push", "-q", cwd=clone)

    plugin = outer / "custom_nodes" / "Demo.disabled"
    plugin.mkdir(parents=True)
    (plugin / "main.py").write_text("plugin v1", encoding="utf-8")
    # 与线上 ComfyUI-Manager.disabled 相同的残缺形态：无 HEAD/config/index。
    (plugin / ".git" / "objects").mkdir(parents=True)
    (plugin / ".git" / "refs").mkdir(parents=True)
    (plugin / ".git" / "FETCH_HEAD").write_text("deadbeef\t\tbranch 'main' of nowhere", encoding="utf-8")

    utils = _make_utils()
    outer_head_before = _git("rev-parse", "HEAD", cwd=outer)
    outer_origin_before = _git("rev-parse", "origin/main", cwd=outer)

    assert utils.is_git_repo(plugin) is False
    is_valid, message = utils.validate_repo(plugin)
    assert is_valid is False and "Git" in message

    ok, pull_message = utils.pull(plugin, None, force=False, backup=False)
    assert ok is False and "Git" in pull_message
    assert utils.get_all_commits(plugin, limit=5, branch="main") == []
    ok, checkout_message = utils.checkout_commit(plugin, "HEAD", backup=False)
    assert ok is False and checkout_message

    assert _git("rev-parse", "HEAD", cwd=outer) == outer_head_before
    assert _git("rev-parse", "origin/main", cwd=outer) == outer_origin_before
    assert (clone / "main.py").read_text(encoding="utf-8") == "outer v2"


def test_valid_disabled_plugin_still_updates_itself(tmp_path: Path):
    """.git 完整的 .disabled 插件仍可正常更新，且只改自己的文件。"""
    work, remote, _clone = _init_repo_with_remote(tmp_path, "inner")
    custom_nodes = tmp_path / "custom_nodes"
    custom_nodes.mkdir()
    plugin = custom_nodes / "Inner.disabled"
    _git("clone", "-q", str(remote), str(plugin))
    (work / "main.py").write_text("v2", encoding="utf-8")
    _git("commit", "-qam", "c2", cwd=work)
    _git("push", "-q", cwd=work)

    utils = _make_utils()
    assert utils.is_git_repo(plugin) is True
    assert utils.validate_repo(plugin)[0] is True
    ok, message = utils.pull(plugin, None, force=False, backup=False)
    assert ok is True, message
    assert (plugin / "main.py").read_text(encoding="utf-8") == "v2"


@pytest.mark.skipif(os.name != "nt", reason="进程树超时回收针对 Windows 子进程行为")
def test_run_command_timeout_kills_grandchild_and_returns_promptly(tmp_path: Path):
    """直接子进程派生的孙进程占着管道时，超时仍须迅速返回并清理整棵进程树。"""
    psutil = pytest.importorskip("psutil")
    pid_file = tmp_path / "child.pid"
    sleeper = tmp_path / "sleeper.py"
    sleeper.write_text(
        "import subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"open(r'{pid_file}', 'w').write(str(child.pid))\n"
        "time.sleep(60)\n",
        encoding="utf-8",
    )
    fake_git = tmp_path / "git.cmd"
    fake_git.write_text(f'@echo off\r\n"{sys.executable}" "{sleeper}"\r\n', encoding="utf-8")

    utils = GitUtils(git_path=str(fake_git), timeout=3)
    utils._get_git_mirror_priority_list = lambda: [None]
    started = time.monotonic()
    ok, _stdout, stderr = utils._run_command(["status"], tmp_path, timeout=3)
    elapsed = time.monotonic() - started

    assert ok is False
    assert "超时" in stderr
    assert elapsed < 10, f"超时未生效：耗时 {elapsed:.1f}s"
    child_pid = int(pid_file.read_text(encoding="utf-8"))
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and psutil.pid_exists(child_pid):
        time.sleep(0.1)
    assert not psutil.pid_exists(child_pid), "孙进程仍存活，超时清理未覆盖进程树"


def test_normal_command_result_preserved(tmp_path: Path):
    """改造为 Popen 后普通命令的输出与退出码仍正确传递。"""
    repo = tmp_path / "plain"
    _git("init", "-q", "-b", "main", str(repo))
    for key, value in (("user.email", "test@example.com"), ("user.name", "test")):
        _git("config", key, value, cwd=repo)
    (repo / "a.txt").write_text("a", encoding="utf-8")
    _git("add", ".", cwd=repo)
    _git("commit", "-qm", "init", cwd=repo)
    utils = _make_utils()
    ok, stdout, _stderr = utils._run_command(["rev-parse", "--abbrev-ref", "HEAD"], repo)
    assert ok is True and stdout == "main"
    ok, _stdout, stderr = utils._run_command(["rev-parse", "definitely-not-a-ref"], repo)
    assert ok is False and stderr
