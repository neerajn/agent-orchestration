import json
import subprocess
import sys
from pathlib import Path

from lib.usage import Totals, fmt_tokens, load_prices, parse_transcript, tier_of

ROOT = Path(__file__).resolve().parent.parent


def entry(mid, model, inp, out, read=0, w1h=0, ts="2026-12-05T10:00:00.000Z", **extra):
    return {"type": "assistant", "timestamp": ts, "cwd": "/work/proj", "message": {
        "id": mid, "model": model, "content": extra.get("content", []), "usage": {
            "input_tokens": inp, "output_tokens": out, "cache_read_input_tokens": read,
            "cache_creation_input_tokens": w1h,
            "cache_creation": {"ephemeral_1h_input_tokens": w1h, "ephemeral_5m_input_tokens": 0},
            "output_tokens_details": {"thinking_tokens": extra.get("thinking", 0)}}}}


def write(path, entries):
    path.write_text("\n".join(json.dumps(e) for e in entries) + "\n")
    return path


def test_tier_of():
    assert tier_of("claude-fable-5-2") == "fable"
    assert tier_of("claude-opus-5-5") == "opus"
    assert tier_of("claude-haiku-5-5-20261001") == "haiku"
    assert tier_of(None) == "other"


def test_usage_counted_once_per_message_id(tmp_path):
    f = write(tmp_path / "s.jsonl", [
        entry("m1", "claude-opus-5-5", 10, 100, read=1000),
        entry("m1", "claude-opus-5-5", 10, 100, read=1000),   # same response, second content block
        entry("m2", "claude-haiku-5-5", 5, 50, read=200, w1h=300),
        {"type": "user", "message": {"content": "hi"}},
        "not an entry",
    ])
    st = parse_transcript(f)
    assert st.by_tier["opus"].requests == 1 and st.by_tier["opus"].cache_read == 1000
    assert st.by_tier["haiku"].cache_write_1h == 300
    assert st.peak_context == 1010 and st.last_context == 505
    assert st.cwd == "/work/proj"


def test_shared_counted_set_skips_fork_copies(tmp_path):
    main = write(tmp_path / "main.jsonl", [entry("m1", "claude-opus-5-5", 10, 100)])
    fork = write(tmp_path / "fork.jsonl", [entry("m1", "claude-opus-5-5", 10, 100),
                                           entry("m9", "claude-haiku-5-5", 1, 2)])
    counted = set()
    parse_transcript(main, counted=counted)
    st = parse_transcript(fork, counted=counted)
    assert "opus" not in st.by_tier and st.by_tier["haiku"].requests == 1


def test_since_filter_and_big_results(tmp_path):
    tool_use = entry("m1", "claude-opus-5-5", 1, 1, content=[{"type": "tool_use", "id": "t1", "name": "Bash"}])
    result = {"type": "user", "timestamp": "2026-12-05T10:00:01.000Z", "message": {"content": [
        {"type": "tool_result", "tool_use_id": "t1", "content": [{"type": "text", "text": "x" * 30000}]}]}}
    old = entry("m0", "claude-opus-5-5", 999, 999, ts="2026-11-01T00:00:00.000Z")
    f = write(tmp_path / "s.jsonl", [old, tool_use, result])
    st = parse_transcript(f, since_iso="2026-12-01T00:00:00", big_result_chars=20000)
    assert st.by_tier["opus"].input == 1
    assert st.big_results == [(30000, "Bash")]


def test_cost_and_cache_hit():
    t = Totals(input=1_000_000, output=1_000_000, cache_read=1_000_000, cache_write_1h=1_000_000)
    prices = load_prices()
    # opus: 4 input + 20 output + 0.20 cache read + 4 * 2.0 one-hour cache write
    assert round(t.cost("opus", prices), 2) == 32.20
    assert round(t.cache_hit, 3) == round(1 / 3, 3)


def test_fmt_tokens():
    assert [fmt_tokens(n) for n in (950, 1500, 84_000, 1_300_000, 3_670_000_000)] == \
        ["950", "1.5k", "84k", "1.3M", "3.67B"]


def test_statusline_renders_main_and_subagents(tmp_path):
    main = write(tmp_path / "sess.jsonl", [entry("m1", "claude-opus-5-5", 100, 2000, read=80_000)])
    sub = tmp_path / "sess" / "subagents"
    sub.mkdir(parents=True)
    write(sub / "agent-a1.jsonl", [entry("s1", "claude-haiku-5-5", 10, 500, read=30_000)])
    p = subprocess.run([sys.executable, str(ROOT / "bin" / "statusline.py")], capture_output=True, text=True,
                       input=json.dumps({"transcript_path": str(main), "model": {"id": "claude-opus-5-5"},
                                         "context_window": {"context_window_size": 200_000}}),
                       env={"MODEL_ROUTER_STATE": str(tmp_path / "state"), "PATH": "/usr/bin:/bin"})
    line = p.stdout.strip()
    assert p.returncode == 0 and "\n" not in line
    for part in ("opus-5-5", "ctx 80k", "40%", "main 82k", "sub 31k", "haiku 100%", "cache"):
        assert part in line, (part, line)


def test_statusline_survives_empty_and_bad_input(tmp_path):
    for raw in ("", "{}", "garbage"):
        p = subprocess.run([sys.executable, str(ROOT / "bin" / "statusline.py")], input=raw,
                           capture_output=True, text=True,
                           env={"MODEL_ROUTER_STATE": str(tmp_path / "state"), "PATH": "/usr/bin:/bin"})
        assert p.returncode == 0 and p.stdout.count("\n") == 1
