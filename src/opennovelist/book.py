"""1冊ぶんの作業フォルダ（book）の読み書き、設定、承認の記録。"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import TypeVar

import yaml
from pydantic import BaseModel, Field, ValidationError

from .models import (
    Chapters,
    Character,
    Concept,
    Ledger,
    M,
    Plot,
    SceneCard,
    World,
    scene_key,
)

T = TypeVar("T", bound=BaseModel)
CONFIG_NAME = "novelist.yaml"


class HarnessError(Exception):
    """工程の決まりに反した操作。メッセージをそのまま利用者に見せる。"""


class SceneCfg(M):
    target_chars: int = 3000
    min_ratio: float = 0.6
    max_ratio: float = 1.6
    max_revisions: int = 2


class Config(M):
    language: str = "ja"
    backend: str = Field("auto", description="auto / anthropic / claude-cli / fake")
    models: dict[str, str] = Field(default_factory=lambda: {"default": "claude-opus-5-5"})
    effort: dict[str, str] = Field(default_factory=lambda: {"default": "high", "ledger": "medium"})
    scene: SceneCfg = SceneCfg()
    critics: list[str] = Field(default_factory=lambda: ["continuity", "style", "reader"])
    refusal_fallback: bool = True
    git_commit: bool = False

    def model_for(self, role: str) -> str:
        return self.models.get(role) or self.models.get("default", "claude-opus-5-5")

    def effort_for(self, role: str) -> str:
        return self.effort.get(role) or self.effort.get("default", "high")


class _Dumper(yaml.SafeDumper):
    pass


def _str_representer(dumper: yaml.SafeDumper, data: str):
    style = "|" if "\n" in data else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", data, style=style)


_Dumper.add_representer(str, _str_representer)


def dump_yaml(data) -> str:
    if isinstance(data, BaseModel):
        data = data.model_dump()
    return yaml.dump(data, Dumper=_Dumper, allow_unicode=True, sort_keys=False, width=1000)


def load_yaml(path: Path, model: type[T]) -> T:
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        return model.model_validate(raw)
    except FileNotFoundError:
        raise HarnessError(f"ファイルがない: {path}") from None
    except yaml.YAMLError as e:
        raise HarnessError(f"YAML として読めない: {path}\n{e}") from None
    except ValidationError as e:
        lines = [f"  - {'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in e.errors()]
        raise HarnessError(f"形式が違う: {path}\n" + "\n".join(lines)) from None


def safe_name(text: str, fallback: str = "untitled") -> str:
    """題名や話題をファイル名にする。パスの区切りと制御文字を除き、先頭の . を落とす。"""
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", text).strip().lstrip(".")[:60]
    return name or fallback


def find_root(start: Path | None = None) -> Path:
    p = (start or Path.cwd()).resolve()
    for d in [p, *p.parents]:
        if (d / CONFIG_NAME).exists():
            return d
    raise HarnessError(f"{CONFIG_NAME} が見つからない。book のフォルダの中で実行するか、novelist new で作る")


class Book:
    def __init__(self, root: Path):
        self.root = root.resolve()
        self.meta = self.root / ".novelist"
        self.config = load_yaml(self.root / CONFIG_NAME, Config)

    # ---- パス ----
    @property
    def concept_path(self) -> Path: return self.root / "concept.yaml"
    @property
    def style_path(self) -> Path: return self.root / "style.md"
    @property
    def banned_path(self) -> Path: return self.root / "banned.txt"
    @property
    def design_dir(self) -> Path: return self.root / "design"
    @property
    def cards_dir(self) -> Path: return self.root / "cards"
    @property
    def ledger_path(self) -> Path: return self.root / "ledger.yaml"
    @property
    def reviews_dir(self) -> Path: return self.root / "reviews"
    @property
    def research_dir(self) -> Path: return self.root / "research"

    def draft_dir(self, scene_id: str) -> Path:
        scene_key(scene_id)  # 形の違う ID（../ を含むものなど）をパスにしない
        return self.root / "drafts" / scene_id

    def manuscript_path(self, scene_id: str) -> Path:
        ch, _ = scene_key(scene_id)
        return self.root / "manuscript" / f"ch{ch:02d}" / f"{scene_id}.md"

    # ---- 読み込み ----
    def concept(self) -> Concept:
        return load_yaml(self.concept_path, Concept)

    def style(self) -> str:
        return self.style_path.read_text(encoding="utf-8") if self.style_path.exists() else ""

    def characters(self) -> dict[str, Character]:
        out = {}
        for p in sorted((self.design_dir / "characters").glob("*.yaml")):
            c = load_yaml(p, Character)
            out[c.id] = c
        return out

    def world(self) -> World:
        return load_yaml(self.design_dir / "world.yaml", World)

    def plot(self) -> Plot:
        return load_yaml(self.design_dir / "plot.yaml", Plot)

    def chapters(self) -> Chapters:
        return load_yaml(self.design_dir / "chapters.yaml", Chapters)

    def has_design(self) -> bool:
        return all((self.design_dir / n).exists() for n in ("world.yaml", "plot.yaml", "chapters.yaml"))

    def card(self, scene_id: str) -> SceneCard:
        scene_key(scene_id)
        return load_yaml(self.cards_dir / f"{scene_id}.yaml", SceneCard)

    def cards(self, chapter: int | None = None) -> list[SceneCard]:
        paths = sorted(self.cards_dir.glob("S*.yaml"), key=lambda p: scene_key(p.stem))
        cards = [load_yaml(p, SceneCard) for p in paths]
        return [c for c in cards if chapter is None or scene_key(c.id)[0] == chapter]

    def ledger(self) -> Ledger:
        return load_yaml(self.ledger_path, Ledger) if self.ledger_path.exists() else Ledger()

    # ---- 書き込み ----
    def write(self, path: Path, text: str) -> Path:
        # モデルの出力や引数から作ったパスで、book の外へ書かない
        if not path.resolve().is_relative_to(self.root.resolve()):
            raise HarnessError(f"book の外には書けない: {path}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def save_yaml(self, path: Path, data) -> Path:
        return self.write(path, dump_yaml(data))

    def save_ledger(self, ledger: Ledger) -> None:
        self.save_yaml(self.ledger_path, ledger)

    # ---- 承認 ----
    # 承認は対象ファイルの内容のハッシュで記録する。承認後にファイルを書き換えると
    # ハッシュが合わなくなり、承認は無効になる（凍結の強制）。
    def target_files(self, target: str) -> list[Path]:
        if target == "concept":
            return [self.concept_path]
        if target == "style":
            return [self.style_path, self.banned_path]
        if target == "design":
            return sorted(self.design_dir.rglob("*.yaml"))
        if target.startswith("cards:"):
            ch = int(target.split(":", 1)[1])
            return sorted(self.cards_dir.glob(f"S{ch:02d}-*.yaml"))
        raise HarnessError(f"承認の対象が分からない: {target}（concept / style / design / cards:章番号）")

    def _hash(self, target: str) -> str:
        files = [p for p in self.target_files(target) if p.exists()]
        if not files:
            raise HarnessError(f"承認する対象のファイルがまだない: {target}")
        h = hashlib.sha256()
        for p in files:
            h.update(str(p.relative_to(self.root)).encode())
            h.update(p.read_bytes())
        return h.hexdigest()

    def _approvals(self) -> dict:
        p = self.meta / "approvals.yaml"
        return (yaml.safe_load(p.read_text(encoding="utf-8")) or {}) if p.exists() else {}

    def approve(self, target: str) -> None:
        data = self._approvals()
        data[target] = {"hash": self._hash(target), "at": datetime.now().isoformat(timespec="seconds")}
        self.save_yaml(self.meta / "approvals.yaml", data)

    def approval_state(self, target: str) -> str:
        """未承認 / 承認済み / 変更あり（承認後に書き換えられた）"""
        rec = self._approvals().get(target)
        if not rec:
            return "未承認"
        try:
            return "承認済み" if rec["hash"] == self._hash(target) else "変更あり"
        except HarnessError:
            return "未承認"

    def require_approved(self, target: str, label: str) -> None:
        state = self.approval_state(target)
        if state == "未承認":
            raise HarnessError(f"{label}が承認されていない。内容を確かめて `novelist approve {target}` を実行する")
        if state == "変更あり":
            raise HarnessError(f"{label}が承認のあとに書き換えられている。確かめ直して `novelist approve {target}` を実行する")

    # ---- シーンの状態 ----
    def latest_draft(self, scene_id: str) -> tuple[int, str] | None:
        d = self.draft_dir(scene_id)
        nums = sorted(int(p.stem.removeprefix("draft")) for p in d.glob("draft*.md"))
        if not nums:
            return None
        return nums[-1], (d / f"draft{nums[-1]}.md").read_text(encoding="utf-8")

    def is_accepted(self, scene_id: str) -> bool:
        return self.manuscript_path(scene_id).exists()

    def accepted_text(self, scene_id: str) -> str:
        return self.manuscript_path(scene_id).read_text(encoding="utf-8")

    def is_held(self, scene_id: str) -> bool:
        return (self.draft_dir(scene_id) / "HELD.md").exists()

    # ---- 呼び出しの記録 ----
    # モデルに渡した文面と返ってきた文面をすべて残す。あとで「人が決めたこと」と
    # 「AI が書いたこと」を分けて説明できるようにするため。
    def log_call(self, record: dict) -> None:
        calls = self.meta / "calls"
        calls.mkdir(parents=True, exist_ok=True)
        n = len(list(calls.glob("*.json"))) + 1
        record = {"n": n, "at": datetime.now().isoformat(timespec="seconds"), **record}
        (calls / f"{n:05d}_{record.get('role', 'call')}.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
