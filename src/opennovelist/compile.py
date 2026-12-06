"""設計の静的検査。本文を書く前に、筋の矛盾を機械的に見つける。

プログラムのコンパイルにあたる。フラグの前提が満たせない出来事、設置より前に
回収される伏線、存在しない人物を視点にしたカードなどを、モデルを呼ばずに検出する。
"""
from __future__ import annotations

from dataclasses import dataclass

from .book import Book
from .models import SCENE_ID, SceneCard, scene_key


@dataclass
class Problem:
    level: str  # "エラー" / "警告"
    where: str
    message: str

    def __str__(self) -> str:
        return f"[{self.level}] {self.where}: {self.message}"


def _before(a: str, b: str) -> bool:
    return scene_key(a) < scene_key(b)


def check_design(book: Book) -> list[Problem]:
    out: list[Problem] = []
    err = lambda w, m: out.append(Problem("エラー", w, m))
    warn = lambda w, m: out.append(Problem("警告", w, m))

    chars = book.characters()
    world = book.world()
    plot = book.plot()
    chapters = book.chapters()

    if not chars:
        err("design/characters", "人物が1人もいない")

    # シーンの一覧
    scene_ids: list[str] = []
    for ch in chapters.chapters:
        if not ch.scenes:
            warn(f"第{ch.num}章", "シーンが割り付けられていない")
        for s in ch.scenes:
            if not SCENE_ID.match(s.id):
                err(f"第{ch.num}章", f"シーン ID の形式が違う: {s.id}（S01-02 の形で書く）")
                continue
            if scene_key(s.id)[0] != ch.num:
                err(s.id, f"第{ch.num}章にあるが、ID の章番号が違う")
            if s.id in scene_ids:
                err(s.id, "シーン ID が重複している")
            scene_ids.append(s.id)
            if not s.change.strip():
                warn(s.id, "何が変わるかが書かれていない。変わらないシーンは削るか、隣と合わせる")
            if s.pov and s.pov not in chars:
                err(s.id, f"視点の人物 {s.pov} が人物シートにない")
    known = set(scene_ids)

    def scene_ok(where: str, sid: str, label: str, required: bool = True) -> bool:
        if not sid:
            if required:
                warn(where, f"{label}が決まっていない")
            return False
        if sid not in known:
            err(where, f"{label} {sid} が章立てにない")
            return False
        return True

    # ID の重複
    for label, items in (("出来事", plot.events), ("伏線", plot.foreshadows), ("筋", plot.threads),
                         ("ビート", plot.beats), ("秘密", world.secrets)):
        seen = set()
        for it in items:
            if it.id in seen:
                err(it.id, f"{label}の ID が重複している")
            seen.add(it.id)

    # 出来事とフラグ：前提のフラグは、より前のシーンの出来事が立てていなければならない
    setters: dict[str, list] = {}
    for ev in plot.events:
        for f in ev.sets:
            setters.setdefault(f, []).append(ev)
    for ev in plot.events:
        placed = scene_ok(ev.id, ev.scene, "起きるシーン")
        for f in ev.requires:
            cands = [s for s in setters.get(f, []) if s.id != ev.id]
            if not cands:
                err(ev.id, f"前提のフラグ「{f}」を立てる出来事がない")
                continue
            if placed and not any(s.scene in known and not _before(ev.scene, s.scene) for s in cands):
                first = min((s.scene for s in cands if s.scene in known), key=scene_key, default="未定")
                err(ev.id, f"前提のフラグ「{f}」が立つのは {first} で、この出来事（{ev.scene}）より後になる")

    # 伏線：設置は回収より前
    for fs in plot.foreshadows:
        p_ok = scene_ok(fs.id, fs.plant_scene, "張るシーン")
        if not fs.payoff_scene:
            warn(fs.id, "回収の予定がない。読者には約束に見えるので、回収するか取りやめる")
            continue
        q_ok = scene_ok(fs.id, fs.payoff_scene, "回収するシーン")
        if p_ok and q_ok and not _before(fs.plant_scene, fs.payoff_scene):
            err(fs.id, f"回収（{fs.payoff_scene}）が設置（{fs.plant_scene}）より前か同じシーンになっている")
        if q_ok and fs.deadline_chapter and scene_key(fs.payoff_scene)[0] > fs.deadline_chapter:
            err(fs.id, f"回収の予定（{fs.payoff_scene}）が期限の第{fs.deadline_chapter}章を過ぎている")

    for th in plot.threads:
        a = scene_ok(th.id, th.open_scene, "開くシーン")
        b = scene_ok(th.id, th.close_scene, "閉じるシーン")
        if a and b and _before(th.close_scene, th.open_scene):
            err(th.id, "閉じるシーンが開くシーンより前になっている")

    for sec in world.secrets:
        scene_ok(sec.id, sec.reveal_scene, "明かすシーン", required=False)
        for k in sec.knowers:
            if k not in chars:
                err(sec.id, f"始めから知っている人物 {k} が人物シートにない")

    beat_ids = {b.id for b in plot.beats}
    for ch in chapters.chapters:
        if ch.beat and ch.beat not in beat_ids:
            err(f"第{ch.num}章", f"ビート {ch.beat} が全体プロットにない")

    for c in chars.values():
        for r in c.relations:
            if r.with_id not in chars:
                err(f"人物 {c.id}", f"関係の相手 {r.with_id} が人物シートにない")

    for card in book.cards():
        out.extend(check_card(book, card, chars=chars, world=world, plot=plot, known=known))
    return out


def check_card(book: Book, card: SceneCard, *, chars=None, world=None, plot=None, known=None) -> list[Problem]:
    chars = chars if chars is not None else book.characters()
    world = world or book.world()
    plot = plot or book.plot()
    known = known if known is not None else set(book.chapters().scene_ids())
    out: list[Problem] = []
    err = lambda m: out.append(Problem("エラー", f"カード {card.id}", m))
    warn = lambda m: out.append(Problem("警告", f"カード {card.id}", m))

    if card.id not in known:
        err("章立てにないシーンのカード")
    if card.pov not in chars:
        err(f"視点の人物 {card.pov} が人物シートにない")
    elif card.pov not in card.present:
        err(f"視点の人物 {card.pov} が「場にいる人物」に入っていない")
    for who in [*card.present, *card.mentioned]:
        if who not in chars:
            err(f"人物 {who} が人物シートにない")

    events = {e.id: e for e in plot.events}
    fores = {f.id: f for f in plot.foreshadows}
    secrets = {s.id: s for s in world.secrets}
    for eid in card.events:
        if eid not in events:
            err(f"出来事 {eid} が全体プロットにない")
        elif events[eid].scene != card.id:
            err(f"出来事 {eid} の予定のシーンは {events[eid].scene or '未定'} で、このカードと違う")
    for ev in plot.events:
        if ev.scene == card.id and ev.id not in card.events:
            err(f"このシーンで起きる予定の出来事 {ev.id}（{ev.summary}）がカードにない")
    for fid in card.plant:
        if fid not in fores:
            err(f"張る伏線 {fid} が全体プロットにない")
    for fid in card.payoff:
        if fid not in fores:
            err(f"回収する伏線 {fid} が全体プロットにない")
    for f in plot.foreshadows:
        if f.plant_scene == card.id and f.id not in card.plant:
            err(f"このシーンで張る予定の伏線 {f.id} がカードにない")
        if f.payoff_scene == card.id and f.id not in card.payoff:
            err(f"このシーンで回収する予定の伏線 {f.id} がカードにない")
    for ln in card.learns:
        if ln.fact not in secrets:
            err(f"知る内容 {ln.fact} が世界設定の秘密にない")
        if ln.who != "reader" and ln.who not in chars:
            err(f"知る人物 {ln.who} が人物シートにない")
    for s in world.secrets:
        if s.reveal_scene == card.id and not any(l.who == "reader" and l.fact == s.id for l in card.learns):
            err(f"このシーンで読者に明かす予定の秘密 {s.id} が、カードの learns（who: reader）にない")

    ids = {r.id for r in world.rules} | {p.id for p in world.places}
    for ref in card.world_refs:
        if ref not in ids:
            err(f"世界設定の参照 {ref} が規則にも場所にもない")
    for ref in card.research_refs:
        if not (book.research_dir / ref).exists():
            err(f"資料ノート {ref} が research/ にない")

    # 場面として成り立っているか（価値の変化と転換点がない場面は、情報を伝えるだけになる）
    vs = card.value_shift
    if not vs.start.strip() or not vs.end.strip():
        err("変わるもの（value_shift）が書かれていない")
    elif vs.start.strip() == vs.end.strip():
        err("始めと終わりで何も変わっていない。場面を見直す")
    if not card.turn.strip():
        err("転換点（turn）が書かれていない")
    if not card.goal.strip():
        warn("視点人物の得たいもの（goal）が書かれていない")
    if len(card.flow) < 3:
        warn("流れ（flow）が3行より少ない。書き手が動きを作れない")
    return out


def errors(problems: list[Problem]) -> list[Problem]:
    return [p for p in problems if p.level == "エラー"]
