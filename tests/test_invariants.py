"""ハーネスが守るべき決まりを、コードの変更から守るテスト。

機能のテスト（test_flow.py）と違い、ここは「壊すと小説の質が落ちるが、動作はしてしまう」
種類の間違いを止める。見本の book（examples/last-bus）は実際のモデルの出力なので、
設計の検査や文脈の選別を変えたときの回帰の確認に使う。
"""
from __future__ import annotations

import re
import shutil
import subprocess
from importlib import resources
from pathlib import Path

import pytest

from opennovelist import context as ctx
from opennovelist.book import Book, HarnessError
from opennovelist.cli import main
from opennovelist.compile import check_design
from opennovelist.pipeline import Harness

REPO = Path(__file__).resolve().parents[1]
EXAMPLE = REPO / "examples" / "last-bus"

# プロンプトごとに、ハーネスが埋める項目。プロンプトを足したり項目を変えたりしたら、ここも直す
PROMPT_FIELDS = {
    "ideas": {"n"},
    "concept": set(),
    "research": {"topic"},
    "designer": set(),
    "cards": {"chapter", "scene_ids"},
    "writer": {"target", "scene_id"},
    "reviser": {"target"},
    "critic_continuity": set(),
    "critic_style": set(),
    "critic_reader": set(),
    "ledger": {"chapter"},
    "audit": {"chapter"},
}


def _prompt_text(name: str) -> str:
    return (resources.files("opennovelist") / "prompts" / "ja" / f"{name}.md").read_text(encoding="utf-8")


# ---------- プロンプト ----------

def test_prompt_files_match_the_table():
    files = {p.name.removesuffix(".md") for p in (resources.files("opennovelist") / "prompts" / "ja").iterdir()}
    assert files == set(PROMPT_FIELDS)


@pytest.mark.parametrize("name", sorted(PROMPT_FIELDS))
def test_prompt_has_system_and_task_and_known_fields(name):
    system, sep, task = _prompt_text(name).partition("\n---\n")
    assert sep and system.strip() and task.strip(), "1行目からが system、`---` の後が指示"
    assert set(re.findall(r"\{\{(\w+)\}\}", task)) == PROMPT_FIELDS[name]
    assert "{{" not in system


def test_unfilled_field_is_not_sent_to_the_model(designed):
    h = designed
    (h.book.root / "prompts").mkdir()
    (h.book.root / "prompts" / "writer.md").write_text("書き手\n---\n{{target}} 字、{{typo}} で書く\n", encoding="utf-8")
    before = len(h.backend.calls)
    with pytest.raises(HarnessError, match="typo"):
        h.write("S01-01")
    assert len(h.backend.calls) == before


def test_critics_are_told_to_respect_author_notes():
    for name in ("critic_continuity", "critic_style"):
        assert "作者の指示" in _prompt_text(name)
    assert "人の指示" in _prompt_text("reviser")


# ---------- 雛形 ----------

def test_template_book_loads_and_ignores_call_logs(tmp_path):
    root = tmp_path / "b"
    main(["new", str(root)])
    book = Book(root)
    book.config, book.concept()  # スキーマに合わない雛形はここで落ちる
    assert ".novelist/calls/" in (root / ".gitignore").read_text(encoding="utf-8")
    assert book.approval_state("concept") == "未承認"


# ---------- 見本の book（実際のモデルの出力） ----------

@pytest.fixture
def example(tmp_path) -> Book:
    dest = tmp_path / "last-bus"
    shutil.copytree(EXAMPLE, dest, ignore=shutil.ignore_patterns("calls"))
    return Book(dest)


def test_example_design_still_passes_the_static_check(example):
    assert [str(p) for p in check_design(example)] == []


def test_example_approvals_are_still_valid(example):
    targets = ["concept", "style", "design", *[f"cards:{c.num}" for c in example.chapters().chapters]]
    assert {t: example.approval_state(t) for t in targets} == {t: "承認済み" for t in targets}


def test_example_is_finished_and_export_is_reproducible(example):
    h = Harness(example)
    assert h.next_action()[0] == "done"
    committed = next((EXAMPLE / "export").glob("*.md")).read_text(encoding="utf-8")
    assert h.export().read_text(encoding="utf-8") == committed


def test_example_ledger_has_no_loose_ends(example):
    ledger, plot = example.ledger(), example.plot()
    assert {f.id: ledger.foreshadows[f.id].status for f in plot.foreshadows if f.payoff_scene} == {
        f.id: "回収済み" for f in plot.foreshadows if f.payoff_scene}
    assert set(ledger.events_done) == {e.id for e in plot.events}


def test_example_writer_never_sees_the_ending_or_unrevealed_secrets(example):
    ending = example.concept().ending
    hidden = [s.fact for s in example.world().secrets if not s.reveal_scene]
    assert ending and hidden
    for sid in example.chapters().scene_ids():
        text = ctx.writer_context(example, example.card(sid))
        assert ending not in text
        for fact in hidden:
            assert fact not in text


def test_example_reader_critic_gets_no_design(example):
    card = example.card(example.chapters().scene_ids()[-1])
    text = ctx.reader_context(example, card, "下書き")
    for tagname in ("シーンカード", "台帳", "人物", "文体仕様"):
        assert f"<{tagname}>" not in text


# ---------- モデルの出力や引数を、ファイルのパスにするとき ----------

def test_model_chosen_character_id_cannot_escape_the_book():
    from pydantic import ValidationError

    from opennovelist.models import Character
    for bad in ("../../evil", "a/b", "Aoi", "", ".hidden"):
        with pytest.raises(ValidationError):
            Character(id=bad, name="x")


def test_book_refuses_to_write_outside_its_root(harness, tmp_path):
    with pytest.raises(HarnessError, match="外には書けない"):
        harness.book.write(harness.book.root / ".." / "evil.md", "x")
    assert not (tmp_path / "evil.md").exists()


def test_bad_scene_id_is_rejected_before_touching_files(designed):
    for bad in ("../../etc", "S1-1", "S01-01/../x"):
        with pytest.raises(ValueError):
            designed.write(bad)


def test_titles_and_topics_become_plain_file_names():
    from opennovelist.book import safe_name
    assert safe_name("../../a/b") == "_.._a_b"
    assert "/" not in safe_name("a/b\\c") and safe_name("...") == "untitled"
    assert safe_name("終バスの忘れ物") == "終バスの忘れ物"


# ---------- リポジトリ ----------

def test_no_call_logs_or_secrets_are_tracked():
    r = subprocess.run(["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True)
    if r.returncode != 0:
        pytest.skip("git の管理下にない")
    bad = [f for f in r.stdout.splitlines()
           if "/.novelist/calls/" in f or Path(f).name.startswith(".env") or "__pycache__" in f]
    assert bad == []
