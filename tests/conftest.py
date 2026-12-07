"""偽のモデルで動かす小さな book（2章・3シーン）を作る。"""
from __future__ import annotations

import re

import pytest

from opennovelist.book import Book
from opennovelist.cli import main
from opennovelist.llm import FakeBackend
from opennovelist.models import (
    Beat,
    CardsProposal,
    Chapter,
    Character,
    DesignProposal,
    Event,
    Foreshadow,
    Learn,
    LedgerPatch,
    Place,
    Plot,
    SceneCard,
    SceneSlot,
    Secret,
    ValueShift,
    World,
)
from opennovelist.pipeline import Harness

ENDING_MARK = "屋上で蓮を許す"
FUTURE_BEAT = "三つ目のビートの中身"
SECRET_FACT = "手紙を隠したのは蓮だった"


def make_design() -> DesignProposal:
    return DesignProposal(
        characters=[
            Character(id="aoi", name="葵", role="主人公", summary="姉の手紙を探す高校生"),
            Character(id="ren", name="蓮", role="対立する人", summary="葵の幼なじみ"),
        ],
        world=World(
            when="現代の秋", where="海辺の町",
            places=[Place(id="P01", name="旧校舎", senses="潮の匂い")],
            secrets=[Secret(id="K001", fact=SECRET_FACT, reveal_scene="S02-01", knowers=["ren"])],
        ),
        plot=Plot(
            one_sentence="葵が姉の手紙を探す",
            beats=[Beat(id="B01", name="発端", what="手紙の存在を知る"),
                   Beat(id="B02", name="対決", what="蓮と向き合う"),
                   Beat(id="B03", name="結末", what=FUTURE_BEAT)],
            events=[
                Event(id="E001", summary="葵が封筒を見つける", sets=["封筒を見つけた"], scene="S01-01"),
                Event(id="E002", summary="葵が蓮を問い詰める", requires=["封筒を見つけた"],
                      sets=["蓮を問い詰めた"], scene="S01-02"),
                Event(id="E003", summary="蓮が白状する", requires=["蓮を問い詰めた"], scene="S02-01"),
            ],
            foreshadows=[Foreshadow(id="F001", content="蓮の指のインクの染み",
                                    plant_scene="S01-01", payoff_scene="S02-01", deadline_chapter=2)],
        ),
        chapters=[
            Chapter(num=1, title="封筒", beat="B01", scenes=[
                SceneSlot(id="S01-01", pov="aoi", change="無関心 → 疑い"),
                SceneSlot(id="S01-02", pov="aoi", change="疑い → 対立")]),
            Chapter(num=2, title="白状", beat="B02", scenes=[
                SceneSlot(id="S02-01", pov="aoi", change="対立 → 理解")]),
        ],
    )


def _card(sid: str, **kw) -> SceneCard:
    base = dict(id=sid, pov="aoi", present=["aoi", "ren"], place="旧校舎", when="放課後",
                goal="手紙のありかを知る", turn="蓮が目をそらす", outcome="得られず、疑いが深まる",
                value_shift=ValueShift(start="信頼", end="疑い"),
                flow=["葵が引き出しを開ける", "蓮が止める", "葵が封筒をつかむ"], world_refs=["P01"])
    return SceneCard(**{**base, **kw})


def make_cards(chapter: int) -> CardsProposal:
    if chapter == 1:
        return CardsProposal(cards=[
            _card("S01-01", events=["E001"], plant=["F001"]),
            _card("S01-02", events=["E002"]),
        ])
    return CardsProposal(cards=[
        _card("S02-01", events=["E003"], payoff=["F001"],
              learns=[Learn(who="reader", fact="K001"), Learn(who="aoi", fact="K001")]),
    ])


def prose(user: str) -> str:
    sid = re.search(r"場面（(S\d\d-\d\d)）", user)
    head = f"## {sid.group(1)}\n\n" if sid else ""
    return head + ("葵は引き出しを開けた。潮の匂いがした。\n" * 130)


def all_realized(user: str) -> dict:
    block = re.search(r"<確かめる項目のID>\n(.*?)\n</確かめる項目のID>", user, re.S)
    ids = [l.removeprefix("- ").strip() for l in block.group(1).splitlines()] if block else []
    return {"issues": [], "card_items": [{"id": i, "realized": True, "note": ""} for i in ids],
            "want_more": 0, "summary": "食い違いなし"}


@pytest.fixture
def harness(tmp_path) -> Harness:
    root = tmp_path / "book"
    main(["new", str(root)])
    (root / "concept.yaml").write_text(
        f'title: "封筒"\nlogline: "葵が姉の手紙を探す"\npov: "三人称一元"\nending: "{ENDING_MARK}"\n', encoding="utf-8")
    (root / "style.md").write_text("# 文体仕様\n\n常体。短く書く。\n\n<example>\n潮の匂いがした。\n</example>\n", encoding="utf-8")
    fake = FakeBackend()
    fake.queue("designer", make_design(), make_cards(1), make_cards(2))
    fake.queue("writer", prose)
    fake.queue("critic_continuity", all_realized)
    fake.queue("ledger", LedgerPatch())
    fake.queue("auditor", {"issues": [], "next_notes": [], "summary": "問題なし"})
    return Harness(Book(root), backend=fake)


@pytest.fixture
def designed(harness) -> Harness:
    """設計とカードの承認まで済ませた book。"""
    harness.approve("concept")
    harness.approve("style")
    harness.design()
    harness.approve("design")
    harness.make_cards(1)
    harness.approve("cards:1")
    return harness
