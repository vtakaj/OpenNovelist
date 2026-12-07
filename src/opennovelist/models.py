"""設計資料、台帳、モデルの出力のスキーマ。

モデルに構造化出力させる型（Proposal、Critique など）は、辞書や Optional を避けて
単純な型だけで組む。構造化出力の JSON Schema の制約に収めるため。
"""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

SCENE_ID = re.compile(r"^S(\d{2})-(\d{2})$")


def scene_key(scene_id: str) -> tuple[int, int]:
    """シーン ID（S01-02）を並べ替え用の (章, 順番) にする。"""
    m = SCENE_ID.match(scene_id)
    if not m:
        raise ValueError(f"シーン ID の形式が違う（S01-02 の形で書く）: {scene_id!r}")
    return int(m.group(1)), int(m.group(2))


class M(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------- 企画 ----------

class Promises(M):
    tone: str = Field("", description="調子の約束（笑える、怖い、切ない など）")
    plot: str = Field("", description="筋の約束（何が解決されるのか）")
    character: str = Field("", description="人物の約束（誰がどう変わるのか）")


class Concept(M):
    title: str = ""
    logline: str = Field("", description="誰が、何を求めて、何に阻まれ、どうなる話か。1文")
    genre: str = ""
    audience: str = ""
    form: str = Field("", description="短編／中編／長編／連載")
    target_chars: int = Field(0, description="全体の想定字数")
    pov: str = Field("", description="視点と人称。例：三人称一元、主人公の視点で固定")
    ending: str = Field("", description="最後に何が起き、主人公がどう変わるか")
    promises: Promises = Promises()
    seed: str = Field("", description="着想のもと")
    why_me: str = Field("", description="自分が書く理由")
    comparables: list[str] = Field(default_factory=list, description="似た作品と、それとの違い")
    research_needs: list[str] = Field(default_factory=list, description="取材が必要なこと")
    venue: str = Field("", description="発表先")
    constraints: list[str] = Field(default_factory=list, description="内容の制約")
    open_questions: list[str] = Field(default_factory=list, description="まだ決まっていないこと")


# ---------- 人物 ----------

class Voice(M):
    first_person: str = ""
    second_person: str = Field("", description="相手の呼び方。相手ごとに違うなら書き分ける")
    politeness: str = Field("", description="誰に丁寧で、誰にくだけるか")
    vocabulary: str = Field("", description="仕事の言葉、方言、世代の言葉、使わない言葉")
    rhythm: str = Field("", description="文の長さと間")
    avoids: str = Field("", description="言わないこと、避ける話題")
    samples: list[str] = Field(default_factory=list, description="台詞の見本")


class Relation(M):
    with_id: str
    start: str = ""
    hides: str = ""


CHARACTER_ID = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


class Character(M):
    id: str = Field(description="英数字の短い ID。例：aoi")

    @field_validator("id")
    @classmethod
    def _id_is_a_safe_name(cls, v: str) -> str:
        # ID はファイル名（design/characters/ID.yaml）になる。モデルが決める値なので、ここで形を縛る
        if not CHARACTER_ID.match(v):
            raise ValueError(f"人物の ID は英小文字で始まる英数字と _ だけにする（例：aoi）: {v!r}")
        return v

    name: str
    reading: str = ""
    role: str = Field("", description="主人公／対立する人／助ける人 など")
    summary: str = ""
    want: str = Field("", description="外の目標。本人が口にできるもの")
    need: str = Field("", description="本当に必要なもの。本人は気づいていない")
    lie: str = Field("", description="自分や世界についての思い込み")
    ghost: str = Field("", description="思い込みを生んだ過去の出来事")
    fear: str = ""
    arc: str = Field("", description="始め → 中間 → 終わり の変化")
    looks: list[str] = Field(default_factory=list)
    habits: list[str] = Field(default_factory=list)
    voice: Voice = Voice()
    relations: list[Relation] = Field(default_factory=list)


# ---------- 世界設定 ----------

class Rule(M):
    id: str
    rule: str
    can: str = ""
    cannot: str = ""


class Place(M):
    id: str
    name: str
    senses: str = Field("", description="見えるもの、音、匂い")
    note: str = ""


class Term(M):
    term: str
    reading: str = ""
    meaning: str = ""


class Secret(M):
    """作者だけが知っている事実。reveal_scene まで読者には明かさない。"""
    id: str
    fact: str
    reveal_scene: str = Field("", description="読者に明かすシーン ID。空なら最後まで明かさない")
    knowers: list[str] = Field(default_factory=list, description="物語の始めから知っている人物の ID")


class World(M):
    when: str = ""
    where: str = ""
    rules: list[Rule] = Field(default_factory=list)
    places: list[Place] = Field(default_factory=list)
    organizations: str = ""
    terms: list[Term] = Field(default_factory=list)
    secrets: list[Secret] = Field(default_factory=list)


# ---------- プロット ----------

class Beat(M):
    id: str
    name: str
    position: str = Field("", description="全体のどのあたりか。例：5割")
    what: str = ""
    change: str = Field("", description="主人公の変化")


class Thread(M):
    id: str
    name: str
    kind: str = Field("", description="場所／謎／人物の変化／出来事")
    open_scene: str = ""
    close_scene: str = ""
    promise: str = ""


class Event(M):
    """物語の中で起きる出来事。requires のフラグがすべて立っていないと起こせない。"""
    id: str
    summary: str
    requires: list[str] = Field(default_factory=list, description="前提のフラグ")
    sets: list[str] = Field(default_factory=list, description="起きた結果、立つフラグ")
    scene: str = Field("", description="起きる予定のシーン ID")


class Foreshadow(M):
    id: str
    kind: str = Field("伏線", description="伏線／謎／約束／予告")
    content: str
    plant_scene: str = ""
    payoff_scene: str = ""
    deadline_chapter: int = Field(0, description="この章までに回収する。0 は期限なし")


class Plot(M):
    one_sentence: str = ""
    five_sentences: str = ""
    beats: list[Beat] = Field(default_factory=list)
    threads: list[Thread] = Field(default_factory=list)
    events: list[Event] = Field(default_factory=list)
    foreshadows: list[Foreshadow] = Field(default_factory=list)


class SceneSlot(M):
    id: str
    pov: str = ""
    place_time: str = ""
    change: str = Field("", description="何が変わるか（始め → 終わり）")


class Chapter(M):
    num: int
    title: str = ""
    beat: str = Field("", description="対応するビートの ID")
    what: str = ""
    end_state: str = ""
    hook: str = Field("", description="次を読ませる問い")
    scenes: list[SceneSlot] = Field(default_factory=list)


class Chapters(M):
    chapters: list[Chapter] = Field(default_factory=list)

    def scene_ids(self) -> list[str]:
        return sorted((s.id for c in self.chapters for s in c.scenes), key=scene_key)

    def chapter_of(self, scene_id: str) -> Chapter | None:
        return next((c for c in self.chapters if any(s.id == scene_id for s in c.scenes)), None)


# ---------- シーンカード ----------

class Learn(M):
    who: str = Field(description="人物の ID、または reader")
    fact: str = Field(description="秘密の ID")


class ValueShift(M):
    start: str = Field("", description="場面の始めの状態。例：安全")
    end: str = Field("", description="場面の終わりの状態。例：危険")


class SceneCard(M):
    id: str
    title: str = ""
    kind: str = Field("行動", description="行動／受け止め")
    pov: str = Field(description="視点人物の ID")
    when: str = ""
    elapsed: str = Field("", description="前のシーンからの経過")
    place: str = ""
    present: list[str] = Field(default_factory=list, description="場にいる人物の ID")
    mentioned: list[str] = Field(default_factory=list, description="話に出るだけの人物の ID")
    goal: str = Field("", description="視点人物がこの場面で得たいもの")
    obstacle: str = ""
    turn: str = Field("", description="転換点。何が起きて流れが変わるか")
    outcome: str = Field("", description="結果。得たが代わりに〜／得られずさらに〜")
    value_shift: ValueShift = ValueShift()
    decision: str = Field("", description="次に向かう決断")
    flow: list[str] = Field(default_factory=list, description="場面の中の動き。5〜8行")
    events: list[str] = Field(default_factory=list, description="この場面で起きる出来事の ID")
    plant: list[str] = Field(default_factory=list, description="張る伏線の ID")
    payoff: list[str] = Field(default_factory=list, description="回収する伏線の ID")
    learns: list[Learn] = Field(default_factory=list, description="誰が何を知るか")
    withhold: list[str] = Field(default_factory=list, description="この場面では明かさないこと")
    world_refs: list[str] = Field(default_factory=list, description="関係する規則・場所の ID")
    research_refs: list[str] = Field(default_factory=list, description="使う資料ノートのファイル名")
    open: str = Field("", description="始め方。どの瞬間から入るか")
    close: str = Field("", description="終わり方")
    tone: str = ""
    details: list[str] = Field(default_factory=list, description="入れたい細部")
    target_chars: int = Field(0, description="想定字数。0 なら設定の既定値")


# ---------- 台帳 ----------

class ForeshadowState(M):
    status: Literal["予定", "未回収", "回収済み", "取りやめ"] = "予定"
    plant_scene: str = ""
    payoff_scene: str = ""


class TimelineRow(M):
    scene: str
    when: str = ""
    place: str = ""
    summary: str = ""


class CharacterState(M):
    id: str
    location: str = ""
    body: str = ""
    mood_goal: str = ""
    items: list[str] = Field(default_factory=list)
    arc_stage: str = ""


class RelationState(M):
    a: str
    b: str
    state: str


class ObjectState(M):
    name: str
    state: str = ""
    holder: str = ""


class Unplanned(M):
    kind: str = Field(description="出来事／伏線らしいもの／設定")
    content: str
    scene: str


class Ledger(M):
    at_scene: str = ""
    closed_chapters: list[int] = Field(default_factory=list)
    flags: dict[str, str] = Field(default_factory=dict, description="フラグ → 立てたシーン")
    events_done: dict[str, str] = Field(default_factory=dict, description="出来事 → 起きたシーン")
    foreshadows: dict[str, ForeshadowState] = Field(default_factory=dict)
    knowledge: dict[str, dict[str, str]] = Field(default_factory=dict, description="秘密 → {人物|reader: 知ったシーン}")
    timeline: list[TimelineRow] = Field(default_factory=list)
    characters: list[CharacterState] = Field(default_factory=list)
    relations: list[RelationState] = Field(default_factory=list)
    objects: list[ObjectState] = Field(default_factory=list)
    unplanned: list[Unplanned] = Field(default_factory=list)


# ---------- モデルの出力 ----------

class Issue(M):
    severity: Literal["重大", "軽微"]
    quote: str = Field("", description="該当する箇所の短い引用")
    problem: str
    suggestion: str = ""


class CardItem(M):
    id: str = Field(description="出来事・伏線・秘密の ID")
    realized: bool = Field(description="本文に入っているか")
    note: str = ""


class Critique(M):
    issues: list[Issue] = Field(default_factory=list)
    card_items: list[CardItem] = Field(default_factory=list, description="整合の批評だけが埋める")
    want_more: int = Field(0, description="読者の批評だけが埋める。続きを読みたいか 1〜5。0 は対象外")
    summary: str = ""


class LedgerPatch(M):
    characters: list[CharacterState] = Field(default_factory=list)
    relations: list[RelationState] = Field(default_factory=list)
    objects: list[ObjectState] = Field(default_factory=list)
    unplanned: list[Unplanned] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list, description="台帳や設計と本文の食い違い")


class AuditIssue(M):
    severity: Literal["重大", "軽微"]
    where: str
    problem: str
    fix_target: Literal["本文", "台帳", "設計"]
    change_level: Literal["小", "中", "大"]


class Audit(M):
    issues: list[AuditIssue] = Field(default_factory=list)
    next_notes: list[str] = Field(default_factory=list, description="次の章のカードに反映したいこと")
    summary: str = ""


class DesignProposal(M):
    characters: list[Character]
    world: World
    plot: Plot
    chapters: list[Chapter]


class CardsProposal(M):
    cards: list[SceneCard]
    notes: list[str] = Field(default_factory=list, description="設計と食い違った点、変えたほうがよい設計")


class Idea(M):
    title: str
    what_if: str
    hook: str
    why_fresh: str


class Ideas(M):
    ideas: list[Idea]
