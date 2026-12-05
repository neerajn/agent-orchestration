"""Shared transcript parsing for the status line and the weekly report.

Claude Code writes one JSONL transcript per session under
~/.claude/projects/<project>/<session>.jsonl and one per subagent under
~/.claude/projects/<project>/<session>/subagents/agent-*.jsonl.
Every assistant entry carries message.model and message.usage.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATE_DIR = Path(os.environ.get("MODEL_ROUTER_STATE") or os.path.expanduser("~/.claude/model-router"))
PROJECTS_DIR = Path(os.path.expanduser("~/.claude/projects"))
TIERS = ("fable", "opus", "sonnet", "haiku")


def load_prices() -> dict:
    with open(ROOT / "routing" / "prices.json") as f:
        return json.load(f)


def tier_of(model: str | None) -> str:
    """Map a full model ID such as claude-opus-5-5 to its tier name."""
    m = (model or "").lower()
    if "mythos" in m:
        return "fable"
    for t in TIERS:
        if t in m:
            return t
    return "other"


@dataclass
class Totals:
    input: int = 0
    output: int = 0
    cache_read: int = 0
    cache_write_5m: int = 0
    cache_write_1h: int = 0
    thinking: int = 0
    requests: int = 0

    def add_usage(self, u: dict) -> None:
        self.input += u.get("input_tokens") or 0
        self.output += u.get("output_tokens") or 0
        self.cache_read += u.get("cache_read_input_tokens") or 0
        cc = u.get("cache_creation") or {}
        w5 = cc.get("ephemeral_5m_input_tokens") or 0
        w1 = cc.get("ephemeral_1h_input_tokens") or 0
        if not cc:  # older entries only have the combined figure
            w5 = u.get("cache_creation_input_tokens") or 0
        self.cache_write_5m += w5
        self.cache_write_1h += w1
        self.thinking += (u.get("output_tokens_details") or {}).get("thinking_tokens") or 0
        self.requests += 1

    def merge(self, other: "Totals") -> None:
        for k in self.__dataclass_fields__:
            setattr(self, k, getattr(self, k) + getattr(other, k))

    @property
    def cache_write(self) -> int:
        return self.cache_write_5m + self.cache_write_1h

    @property
    def prompt(self) -> int:
        """Everything sent to the model: fresh input plus cached input."""
        return self.input + self.cache_read + self.cache_write

    @property
    def total(self) -> int:
        return self.prompt + self.output

    @property
    def cache_hit(self) -> float:
        return self.cache_read / self.prompt if self.prompt else 0.0

    def cost(self, tier: str, prices: dict) -> float:
        p = prices["tiers"].get(tier) or prices["tiers"]["other"]
        mult = prices["cache_write_multiplier"]
        return (
            self.input * p["input"]
            + self.output * p["output"]
            + self.cache_read * p["cache_read"]
            + self.cache_write_5m * p["input"] * mult["5m"]
            + self.cache_write_1h * p["input"] * mult["1h"]
        ) / 1_000_000


@dataclass
class FileStats:
    """Usage found in one transcript file."""
    by_tier: dict = field(default_factory=dict)       # tier -> Totals
    peak_context: int = 0                             # largest single prompt
    last_context: int = 0                             # most recent prompt size
    last_model: str = ""
    big_results: list = field(default_factory=list)   # (chars, tool name)
    cwd: str = ""

    def tier(self, name: str) -> Totals:
        return self.by_tier.setdefault(name, Totals())

    def all(self) -> Totals:
        t = Totals()
        for v in self.by_tier.values():
            t.merge(v)
        return t


def _result_chars(content) -> int:
    if isinstance(content, str):
        return len(content)
    if isinstance(content, list):
        return sum(len(b.get("text") or "") for b in content if isinstance(b, dict))
    return 0


def parse_transcript(path, since_iso: str | None = None, big_result_chars: int = 0,
                     counted: set | None = None) -> FileStats:
    """Read one transcript. Entries older than since_iso are skipped.

    An assistant message can be written as several lines sharing one message
    id, each repeating the same usage, so usage is counted once per id.
    Forked subagents copy their parent's history into their own file; pass one
    shared `counted` set across files so those responses are not counted twice.
    """
    stats = FileStats()
    seen: dict = {}        # message id -> (model, usage)
    tool_names: dict = {}  # tool_use id -> tool name
    try:
        f = open(path, errors="replace")
    except OSError:
        return stats
    with f:
        for line in f:
            want_usage = '"usage"' in line
            want_result = big_result_chars and '"tool_result"' in line
            want_tool = big_result_chars and '"tool_use"' in line
            if not (want_usage or want_result or want_tool):
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if since_iso and (d.get("timestamp") or "") < since_iso:
                continue
            msg = d.get("message")
            if not isinstance(msg, dict):
                continue
            if not stats.cwd and d.get("cwd"):
                stats.cwd = d["cwd"]
            content = msg.get("content")
            if d.get("type") == "assistant":
                if isinstance(msg.get("usage"), dict) and msg.get("model") != "<synthetic>":
                    seen[msg.get("id") or d.get("uuid")] = (msg.get("model"), msg["usage"])
                if want_tool and isinstance(content, list):
                    for b in content:
                        if isinstance(b, dict) and b.get("type") == "tool_use":
                            tool_names[b.get("id")] = b.get("name")
            elif want_result and d.get("type") == "user" and isinstance(content, list):
                for b in content:
                    if isinstance(b, dict) and b.get("type") == "tool_result":
                        n = _result_chars(b.get("content"))
                        if n >= big_result_chars:
                            stats.big_results.append((n, tool_names.get(b.get("tool_use_id"), "?")))
    for msg_id, (model, u) in seen.items():
        if counted is not None:
            if msg_id in counted:
                continue
            counted.add(msg_id)
        stats.tier(tier_of(model)).add_usage(u)
        ctx = (u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0) + (
            u.get("cache_creation_input_tokens") or 0)
        stats.peak_context = max(stats.peak_context, ctx)
        stats.last_context = ctx
        stats.last_model = model or ""
    return stats


def subagent_files(transcript_path) -> list:
    """Subagent transcripts belonging to a main session transcript."""
    p = Path(transcript_path)
    d = p.with_suffix("") / "subagents"
    return sorted(d.glob("agent-*.jsonl")) if d.is_dir() else []


def fmt_tokens(n: float) -> str:
    n = float(n)
    if n >= 1_000_000_000:
        return f"{n / 1_000_000_000:.2f}B"
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 10_000:
        return f"{n / 1_000:.0f}k"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return str(int(n))
