"""このリポジトリの規約の検査。`scripts/check.sh lint` と CI の lint ジョブが走らせる。

規約の理由は CLAUDE.md に書いてある。ここを変えるときは、CLAUDE.md も直す。
"""
from __future__ import annotations

import inspect
import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml
from pydantic import BaseModel

from opennovelist import book as book_mod
from opennovelist import models

REPO = Path(__file__).resolve().parents[1]
WORKFLOWS = sorted((REPO / ".github" / "workflows").glob("*.yml"))
# main のルールセット（protect-main）が必須にしているチェックの名前
REQUIRED_CHECKS = {"lint", "test", "build"}


def tracked() -> list[str]:
    r = subprocess.run(["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True)
    if r.returncode != 0:
        pytest.skip("git の管理下にない")
    return r.stdout.splitlines()


def text_of(rel: str) -> str:
    try:
        return (REPO / rel).read_text(encoding="utf-8")
    except (UnicodeDecodeError, FileNotFoundError):
        return ""


# ---------- git に入れてはいけないもの ----------

def test_no_call_logs_or_secrets_are_tracked():
    bad = [f for f in tracked()
           if "/.novelist/calls/" in f or Path(f).name.startswith(".env") or "__pycache__" in f]
    assert bad == []


def test_no_author_specific_values_are_tracked():
    """配布物に、作者の環境に固有の値（ホームのパス、メールアドレス）を残さない。

    特定の名前やドメインを、ここに名指しで書かない。書くと、この検査自体がその値を公開する。
    メールアドレスは、下の許可した宛先のほかは、どれも残さない。
    """
    home = re.compile(r"/Users/[A-Za-z]|/home/[a-z]+/")
    mail = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}")
    allowed = ("@users.noreply.github.com", "@example.com", "@example.org")
    me = Path(__file__).relative_to(REPO).as_posix()
    hits = []
    for f in tracked():
        for n, line in enumerate(text_of(f).splitlines(), 1):
            if f != me and home.search(line):
                hits.append(f"{f}:{n}: ホームのパス")
            hits += [f"{f}:{n}: メールアドレス {m}" for m in mail.findall(line) if not m.endswith(allowed)]
    assert hits == []


def test_no_hardcoded_tmp_in_code():
    """一時ファイルは tempfile か $TMPDIR に置く（サンドボックスでは /tmp に書けない）。"""
    allowed = "${TMPDIR:-/tmp}"
    hits = [f"{f}:{n}" for f in tracked() if f.startswith(("src/", "scripts/", "hooks/"))
            for n, line in enumerate(text_of(f).splitlines(), 1)
            if "/tmp/" in line.replace(allowed, "") or re.search(r"""["']/tmp["']""", line)]
    assert hits == []


# ---------- スキーマ ----------

def test_no_yaml_boolean_words_as_field_names():
    """YAML 1.1 は no / yes / on / off / y / n を真偽値として読む。項目名に使うと、読み戻したときに壊れる。"""
    words = {"no", "yes", "on", "off", "y", "n", "true", "false", "null"}
    classes = [c for mod in (models, book_mod) for _, c in inspect.getmembers(mod, inspect.isclass)
               if issubclass(c, BaseModel) and c.__module__ == mod.__name__]
    assert len(classes) > 20
    bad = [f"{c.__name__}.{name}" for c in classes for name in c.model_fields if name.lower() in words]
    assert bad == []


# ---------- CI ----------

def test_workflow_jobs_match_the_required_checks():
    jobs = set()
    for wf in WORKFLOWS:
        jobs |= set(yaml.safe_load(wf.read_text(encoding="utf-8"))["jobs"])
    assert jobs == REQUIRED_CHECKS, "ジョブ名を変えるときは、ルールセットの必須チェックも変える"


@pytest.mark.parametrize("wf", WORKFLOWS, ids=lambda p: p.name)
def test_workflow_is_locked_down(wf):
    text = wf.read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    assert data.get("permissions") == {"contents": "read"}, "既定の権限は読み取りだけにする"
    triggers = data.get(True) or data.get("on")  # YAML は on を真偽値として読む
    assert "pull_request_target" not in triggers
    for name, cfg in triggers.items():
        assert not (cfg or {}).keys() & {"paths", "paths-ignore"}, f"{name}: 経路フィルターを付けない（必須チェックが報告されなくなる）"
    for job in data["jobs"].values():
        assert "matrix" not in (job.get("strategy") or {}), "matrix はジョブ名に版が付き、必須チェックの名前とずれる"
        assert "timeout-minutes" in job
    uses = re.findall(r"uses:\s*(\S+)", text)
    assert uses and all(re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", u) for u in uses), "Action はコミットで固定する"


def test_dependabot_covers_actions_and_python():
    data = yaml.safe_load((REPO / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
    assert {u["package-ecosystem"] for u in data["updates"]} == {"github-actions", "uv"}


# ---------- シェル ----------

def shell_files() -> list[str]:
    return [f for f in tracked() if f.endswith(".sh") or f.startswith("hooks/")]


def test_shell_conventions():
    assert shell_files()
    hits = []
    for f in shell_files():
        for n, line in enumerate(text_of(f).splitlines(), 1):
            code = line.split("#", 1)[0] if line.lstrip().startswith("#") else line
            if re.search(r"(^|[;&|(\s])rm\s", code) and "command rm" not in code:
                hits.append(f"{f}:{n}: rm は command rm と書く（rm -i の別名を避ける）")
            if re.search(r"sed[^|;&]*-i(\s|$)", code) and "sed -i ''" not in code:
                hits.append(f"{f}:{n}: sed -i は BSD 形式（sed -i ''）で書く")
    assert hits == []


def test_hooks_and_scripts_are_executable():
    assert all(os.access(REPO / f, os.X_OK) for f in shell_files())


# ---------- 公開リポジトリに要るもの ----------

def test_license_and_security_policy_exist():
    assert "MIT License" in text_of("LICENSE")
    assert "Report a vulnerability" in text_of("SECURITY.md")
