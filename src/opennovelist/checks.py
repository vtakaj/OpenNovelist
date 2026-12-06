"""本文の機械検査。字数、決まり文句、同じ文末の連続を数える。モデルは呼ばない。"""
from __future__ import annotations

import re
import statistics
from dataclasses import dataclass, field


@dataclass
class CheckResult:
    chars: int = 0
    narration_sentences: int = 0
    mean_len: float = 0.0
    stdev_len: float = 0.0
    dialogue_ratio: int = 0
    banned: list[tuple[str, int, list[str]]] = field(default_factory=list)  # (規則, 件数, 例)
    ending_runs: list[tuple[str, int, str]] = field(default_factory=list)   # (文末, 回数, 先頭)

    @property
    def banned_total(self) -> int:
        return sum(n for _, n, _ in self.banned)

    def to_markdown(self) -> str:
        L = [f"- 字数（空白を除く）：{self.chars}",
             f"- 地の文：{self.narration_sentences} 文、平均 {self.mean_len:.0f} 字、標準偏差 {self.stdev_len:.0f} 字",
             f"- 会話の割合：{self.dialogue_ratio}%", "", "決まり文句："]
        if self.banned:
            per = self.banned_total * 1000 / self.chars if self.chars else 0
            L += [f"- `{r}`：{n} 件（{'、'.join(ex)}）" for r, n, ex in self.banned]
            L.append(f"- 合計 {self.banned_total} 件（1,000字あたり {per:.1f} 件）")
        else:
            L.append("- 該当なし")
        L += ["", f"同じ文末が{RUN}回以上続く箇所："]
        L += [f"- 「{e}」が {n} 回：「{h}…」から" for e, n, h in self.ending_runs] or ["- 該当なし"]
        return "\n".join(L)


RUN = 4  # 同じ文末がこの回数続いたら報告する


def body_of(text: str) -> str:
    """見出し行を除いた本文。"""
    return "\n".join(l for l in text.splitlines() if not l.startswith("#")).strip()


def count_chars(text: str) -> int:
    return len(re.sub(r"\s", "", body_of(text)))


def _sentences(body: str) -> list[str]:
    out, buf, depth = [], "", 0
    for ch in body:
        if ch == "\n":
            if buf.strip():
                out.append(buf.strip())
            buf, depth = "", 0
            continue
        buf += ch
        if ch in "「『":
            depth += 1
        elif ch in "」』":
            depth = max(0, depth - 1)
        elif ch in "。！？" and depth == 0:
            out.append(buf.strip())
            buf = ""
    if buf.strip():
        out.append(buf.strip())
    return out


def _ending(s: str) -> str:
    """文末の型。最後の1字で見る（「いた」「った」「んだ」は、どれも「た」で終わる文として数える）。"""
    s = s.rstrip("。！？")
    if s.endswith(("」", "』")):
        return "「」"
    return "た" if s[-1:] in "ただ" else s[-1:]


def load_rules(text: str) -> list[str]:
    return [l.strip() for l in text.splitlines() if l.strip() and not l.strip().startswith("#")]


def run_checks(text: str, rules: list[str]) -> CheckResult:
    body = body_of(text)
    res = CheckResult(chars=len(re.sub(r"\s", "", body)))
    narr = [s for s in _sentences(body) if not s.startswith(("「", "『"))]
    res.narration_sentences = len(narr)
    if narr:
        lens = [len(s) for s in narr]
        res.mean_len, res.stdev_len = statistics.mean(lens), statistics.pstdev(lens)
    if res.chars:
        res.dialogue_ratio = sum(len(m) for m in re.findall(r"「[^」]*」", body)) * 100 // res.chars
    for rule in rules:
        try:
            found = [m.group(0) for m in re.finditer(rule, body)]
        except re.error:
            continue
        if found:
            res.banned.append((rule, len(found), found[:3]))
    i = 0
    while i < len(narr):
        j = i
        while j + 1 < len(narr) and _ending(narr[j + 1]) == _ending(narr[i]):
            j += 1
        if j - i + 1 >= RUN:
            res.ending_runs.append((_ending(narr[i]), j - i + 1, narr[i][:20]))
        i = j + 1
    return res
