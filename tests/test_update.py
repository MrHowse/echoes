"""deploy/update.sh: a new commit goes live only if its tests pass; a failing one is skipped."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "deploy" / "update.sh"
pytestmark = pytest.mark.skipif(not (shutil.which("git") and shutil.which("bash") and shutil.which("flock")),
                                reason="needs git, bash and flock")


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def commit(repo, msg, test_passes=True):
    (repo / "check.sh").write_text("exit 0\n" if test_passes else "echo broken; exit 1\n")
    (repo / "log.txt").write_text((repo / "log.txt").read_text() + msg + "\n" if (repo / "log.txt").exists() else msg + "\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", msg)
    git(repo, "push", "-q", "origin", "HEAD:main")
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def setup(tmp_path, monkeypatch):
    env = dict(os.environ, HOME=str(tmp_path), XDG_CACHE_HOME=str(tmp_path / "cache"), TMPDIR=str(tmp_path),
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.invalid", GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    for k in env:
        if k.startswith("GIT_"):
            monkeypatch.setenv(k, env[k])                          # for git() below too
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(tmp_path / "origin.git")], check=True)
    dev = tmp_path / "dev"
    subprocess.run(["git", "clone", "-q", str(tmp_path / "origin.git"), str(dev)], check=True, env=env)
    git(dev, "checkout", "-qb", "main")
    first = commit(dev, "first")
    live = tmp_path / "echoes"
    subprocess.run(["git", "clone", "-q", "-b", "main", str(tmp_path / "origin.git"), str(live)], check=True, env=env)
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "systemctl").write_text(f'#!/bin/sh\necho "$@" >> "{tmp_path}/restarts"\n')
    (bin_ / "systemctl").chmod(0o755)
    env.update(PATH=f"{bin_}:{env['PATH']}", RACE_TEST_CMD="sh check.sh")

    def run():
        r = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60)
        restarts = (tmp_path / "restarts").read_text().splitlines() if (tmp_path / "restarts").exists() else []
        return r.returncode, r.stdout, restarts, git(live, "rev-parse", "HEAD")

    return dev, live, first, run, tmp_path


def test_good_commits_go_live_bad_ones_are_skipped(setup):
    dev, live, first, run, tmp = setup
    assert run() == (0, "", [], first)                            # nothing new: silent

    good = commit(dev, "second")
    code, out, restarts, head = run()
    assert code == 0 and head == good and restarts == ["--user restart race-condition"]
    assert "updated" in out and git(live, "rev-parse", "--abbrev-ref", "HEAD") == "main"

    bad = commit(dev, "third", test_passes=False)
    code, out, restarts, head = run()
    assert code == 1 and "FAILED" in out and "broken" in out and head == good and len(restarts) == 1
    assert run()[:2] == (0, "")                                    # remembered: not tested again
    assert not list(tmp.glob("race-update.*"))                     # worktrees cleaned up

    fixed = commit(dev, "fourth")
    code, out, restarts, head = run()
    assert code == 0 and head == fixed and len(restarts) == 2 and bad not in out


def test_local_changes_are_never_overwritten(setup):
    dev, live, first, run, _ = setup
    commit(dev, "second")
    (live / "log.txt").write_text("edited on the Pi\n")
    code, out, restarts, head = run()
    assert code == 1 and "uncommitted" in out and head == first and restarts == []
    assert (live / "log.txt").read_text() == "edited on the Pi\n"
