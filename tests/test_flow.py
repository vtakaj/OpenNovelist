from __future__ import annotations

import pytest
import yaml

from opennovelist import context as ctx
from opennovelist.book import HarnessError, dump_yaml
from opennovelist.checks import run_checks
from opennovelist.compile import check_design, errors
from opennovelist.llm import Refused
from opennovelist.llm.base import parse_reply, strict_schema
from opennovelist.models import Critique, DesignProposal

from conftest import ENDING_MARK, FUTURE_BEAT, SECRET_FACT


# ---------- ゲート ----------

def test_design_needs_approved_concept_and_style(harness):
    with pytest.raises(HarnessError, match="企画書が承認されていない"):
        harness.design()


def test_style_with_todo_cannot_be_approved(harness):
    harness.book.style_path.write_text("# 文体仕様\nTODO 見本\n", encoding="utf-8")
    with pytest.raises(HarnessError, match="TODO"):
        harness.approve("style")


def test_concept_without_ending_cannot_be_approved(harness):
    harness.book.concept_path.write_text('logline: "x"\npov: "y"\n', encoding="utf-8")
    with pytest.raises(HarnessError, match="ending"):
        harness.approve("concept")


def test_editing_after_approval_invalidates_it(designed):
    b = designed.book
    assert b.approval_state("design") == "承認済み"
    p = b.design_dir / "plot.yaml"
    p.write_text(p.read_text(encoding="utf-8") + "\n# 書き換えた\n", encoding="utf-8")
    assert b.approval_state("design") == "変更あり"
    with pytest.raises(HarnessError, match="承認のあとに書き換えられている"):
        designed.write("S01-01")


def test_cannot_write_without_approved_cards(designed):
    b = designed.book
    card = b.cards_dir / "S01-01.yaml"
    card.write_text(card.read_text(encoding="utf-8").replace("蓮が目をそらす", "蓮が笑う"), encoding="utf-8")
    with pytest.raises(HarnessError, match="シーンカードが承認のあとに書き換えられている"):
        designed.write("S01-01")


def test_scenes_must_be_written_in_order(designed):
    with pytest.raises(HarnessError, match="S01-01 がまだ採用されていない"):
        designed.write("S01-02")


def test_cards_for_next_chapter_need_closed_chapter(designed):
    with pytest.raises(HarnessError, match="第1章がまだ閉じられていない"):
        designed.make_cards(2)


# ---------- 設計の静的検査 ----------

def _edit_plot(h, fn):
    p = h.book.design_dir / "plot.yaml"
    data = yaml.safe_load(p.read_text(encoding="utf-8"))
    fn(data)
    p.write_text(dump_yaml(data), encoding="utf-8")


def test_compile_passes_on_good_design(designed):
    assert errors(check_design(designed.book)) == []


def test_compile_catches_flag_set_after_use(designed):
    def swap(d):  # 前提を立てる出来事を、使う出来事より後のシーンに移す
        d["events"][0]["scene"] = "S02-01"
    _edit_plot(designed, swap)
    msgs = [str(p) for p in errors(check_design(designed.book))]
    assert any("封筒を見つけた" in m and "後になる" in m for m in msgs)


def test_compile_catches_flag_nobody_sets(designed):
    _edit_plot(designed, lambda d: d["events"][1]["requires"].append("鍵を手に入れた"))
    assert any("立てる出来事がない" in str(p) for p in errors(check_design(designed.book)))


def test_compile_catches_payoff_before_plant(designed):
    def swap(d):
        d["foreshadows"][0].update(plant_scene="S02-01", payoff_scene="S01-01")
    _edit_plot(designed, swap)
    assert any("回収" in str(p) and "設置" in str(p) for p in errors(check_design(designed.book)))


def test_compile_catches_card_missing_planned_event(designed):
    p = designed.book.cards_dir / "S01-02.yaml"
    data = yaml.safe_load(p.read_text(encoding="utf-8"))
    data["events"] = []
    p.write_text(dump_yaml(data), encoding="utf-8")
    assert any("E002" in str(x) and "カードにない" in str(x) for x in errors(check_design(designed.book)))


# ---------- 文脈の組み立て ----------

def test_writer_context_hides_future_and_secrets(designed):
    b = designed.book
    text = ctx.writer_context(b, b.card("S01-01"))
    assert "手紙の存在を知る" in text          # 今のビートは見える
    assert FUTURE_BEAT not in text            # 先のビートは見えない
    assert "蓮と向き合う" not in text
    assert ENDING_MARK not in text            # 結末は見えない
    assert "蓮が白状する" not in text          # 先の出来事は見えない
    assert "蓮の指のインクの染み" in text      # 張る伏線は見える
    # 蓮は場にいて秘密を知っているので、書き手には見せるが、読者に明かすなと添える
    assert SECRET_FACT in text and "読者に明かさない" in text


def test_writer_context_omits_secret_nobody_present_knows(designed):
    b = designed.book
    p = b.cards_dir / "S01-01.yaml"
    data = yaml.safe_load(p.read_text(encoding="utf-8"))
    data["present"] = ["aoi"]
    p.write_text(dump_yaml(data), encoding="utf-8")
    assert SECRET_FACT not in ctx.writer_context(b, b.card("S01-01"))


def test_reader_critic_gets_no_design(designed):
    b = designed.book
    text = ctx.reader_context(b, b.card("S01-01"), "下書きの本文")
    assert "シーンカード" not in text and "蓮が目をそらす" not in text


# ---------- 執筆から章末まで ----------

def test_full_flow(designed):
    h, b = designed, designed.book
    r = h.write("S01-01")
    assert r["blockers"] == [] and r["draft"] == 1
    assert (b.draft_dir("S01-01") / "review1.md").exists()

    changes = h.accept("S01-01")
    led = b.ledger()
    assert led.flags == {"封筒を見つけた": "S01-01"}
    assert led.events_done == {"E001": "S01-01"}
    assert led.foreshadows["F001"].status == "未回収"
    assert any("フラグ" in c for c in changes)
    assert b.is_accepted("S01-01")

    with pytest.raises(HarnessError, match="まだ採用されていないシーンがある"):
        h.close(1)
    h.write("S01-02")
    h.accept("S01-02")
    assert "蓮を問い詰めた" in b.ledger().flags

    h.close(1)
    assert h.next_action()[1] == "approve ledger:1"
    h.approve("ledger:1")
    assert b.ledger().closed_chapters == [1]

    h.make_cards(2)
    h.approve("cards:2")
    # 2章の書き手には、1章で立ったフラグと未回収の伏線が渡る
    text = ctx.writer_context(b, b.card("S02-01"))
    assert "封筒を見つけた" in text and "蓮の指のインクの染み" in text
    h.write("S02-01")
    h.accept("S02-01")
    led = b.ledger()
    assert led.foreshadows["F001"].status == "回収済み"
    assert led.knowledge["K001"] == {"ren": "始めから", "reader": "S02-01", "aoi": "S02-01"}

    h.close(2)
    h.approve("ledger:2")
    assert h.next_action()[0] == "done"
    out = h.export().read_text(encoding="utf-8")
    assert "第1章 封筒" in out and "## S01-01" not in out
    # モデルに渡した文面がすべて残っている
    assert len(list((b.meta / "calls").glob("*.json"))) == len(h.backend.calls)


def test_unrealized_card_item_blocks_accept(designed):
    h = designed
    h.backend.queues["critic_continuity"] = [
        {"issues": [], "card_items": [{"id": "E001", "realized": True, "note": ""}], "want_more": 0, "summary": ""}]
    r = h.write("S01-01")
    assert any("F001" in x for x in r["blockers"])          # 伏線が確かめられていない
    # 往復の上限まで改稿している（下書き1 + 改稿2回）
    assert r["draft"] == 1 + h.book.config.scene.max_revisions
    with pytest.raises(HarnessError, match="重大な指摘が残っている"):
        h.accept("S01-01")
    with pytest.raises(HarnessError, match="--reason"):
        h.accept("S01-01", force=True)
    h.accept("S01-01", force=True, reason="伏線は次の場面で張り直す")
    rec = yaml.safe_load((h.book.meta / "accepts.yaml").read_text(encoding="utf-8"))["S01-01"]
    assert rec["forced"] is True and rec["reason"]


def test_length_out_of_range_blocks(designed):
    h = designed
    h.backend.queues["writer"] = ["## S01-01\n\n短い。"]
    r = h.write("S01-01")
    assert any("字数" in x for x in r["blockers"])


def test_refusal_holds_scene(designed):
    h = designed
    h.backend.queues["writer"] = [Refused("断った")]
    with pytest.raises(HarnessError, match="保留"):
        h.write("S01-01")
    assert h.book.is_held("S01-01")
    assert h.next_action()[0] == "human"


def test_note_revises_existing_draft(designed):
    h = designed
    h.write("S01-01")
    with pytest.raises(HarnessError, match="下書き 1 がある"):
        h.write("S01-01")
    r = h.write("S01-01", note="冒頭を短く")
    assert r["draft"] == 2
    revise_call = [c for c in h.backend.calls if "<人の指示>" in c["user"]][-1]
    assert "冒頭を短く" in revise_call["user"]


def test_note_survives_auto_revision_and_reaches_critics(designed):
    """人の指示は、その後の自動の改稿と批評役にも引き継ぐ（批評に従って元に戻させない）。"""
    h = designed
    h.write("S01-01")
    blocking = {"issues": [{"severity": "重大", "quote": "", "problem": "説明的", "suggestion": ""}],
                "card_items": [], "want_more": 0, "summary": ""}
    h.backend.queue("critic_style", blocking)
    h.write("S01-01", note="冒頭を短く")
    revises = [c for c in h.backend.calls if c["role"] == "writer" and "<批評>" in c["user"]]
    assert len(revises) >= 2 and all("冒頭を短く" in c["user"] for c in revises)
    critics = [c for c in h.backend.calls if c["role"] in ("critic_style", "critic_continuity")]
    assert "<作者の指示>" in critics[-1]["user"]
    assert "<作者の指示>" not in [c for c in h.backend.calls if c["role"] == "critic_reader"][-1]["user"]


def test_next_action_walks_the_stages(harness):
    h = harness
    assert h.next_action()[1] == "approve concept"
    h.approve("concept")
    assert h.next_action()[1] == "approve style"
    h.approve("style")
    assert h.next_action()[0] == "design"
    h.design()
    assert h.next_action()[1] == "approve design"
    h.approve("design")
    assert h.next_action()[:2] == ("cards", "1")
    h.make_cards(1)
    assert h.next_action()[1] == "approve cards:1"
    h.approve("cards:1")
    assert h.next_action()[:2] == ("write", "S01-01")
    h.write("S01-01")
    assert h.next_action()[:2] == ("accept", "S01-01")


# ---------- 部品 ----------

def test_checks_count_cliches_and_endings():
    text = "## S01-01\n\n彼女は息を呑んだ。雨が降っていた。傘がなかった。駅は遠かった。\n「行くの？」\n"
    res = run_checks(text, [r"息を(呑|飲)(ん|む|み)"])
    assert res.banned_total == 1
    assert res.ending_runs == [("た", 4, "彼女は息を呑んだ。")]
    assert res.chars == len("彼女は息を呑んだ。雨が降っていた。傘がなかった。駅は遠かった。「行くの？」")


def test_strict_schema_is_closed_and_fully_required():
    schema = strict_schema(DesignProposal)

    def walk(node):
        if isinstance(node, dict):
            if node.get("type") == "object" and "properties" in node:
                assert node["additionalProperties"] is False
                assert set(node["required"]) == set(node["properties"])
            assert "default" not in node
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(schema)


def test_parse_reply_accepts_fenced_json():
    c = parse_reply('```json\n{"issues": [], "summary": "ok"}\n```', Critique)
    assert c.summary == "ok"
