import json
import time


def out(result):
    return result["hookSpecificOutput"]


# ---- agent_router ---------------------------------------------------------

def test_router_rewrites_model_and_keeps_other_fields(hook):
    r = out(hook("agent_router.py", {"tool_input": {
        "subagent_type": "model-router:log-reader", "model": "opus", "prompt": "p", "description": "d"}}))
    assert "permissionDecision" not in r  # routing must never approve a call by itself
    assert r["updatedInput"] == {"subagent_type": "model-router:log-reader", "model": "haiku",
                                 "prompt": "p", "description": "d"}


def test_router_sets_model_when_none_given(hook):
    r = out(hook("agent_router.py", {"tool_input": {"subagent_type": "Explore", "prompt": "p"}}))
    assert r["updatedInput"]["model"] == "haiku"


def test_router_ignores_unknown_agents_and_matching_model(hook):
    assert hook("agent_router.py", {"tool_input": {"subagent_type": "security-engineer", "model": "opus"}}) is None
    assert hook("agent_router.py", {"tool_input": {"subagent_type": "reviewer", "model": "opus"}}) is None


def test_router_quality_profile_raises_readers(hook, state):
    (state / "profile").write_text("quality\n")
    r = out(hook("agent_router.py", {"tool_input": {"subagent_type": "Explore"}}))
    assert r["updatedInput"]["model"] == "sonnet"
    r = out(hook("agent_router.py", {"tool_input": {"subagent_type": "runner", "model": "opus"}}))
    assert r["updatedInput"]["model"] == "haiku"


def test_router_fails_open_on_garbage(hook):
    assert hook("agent_router.py", None, raw="not json") is None


# ---- read_guard -----------------------------------------------------------

def big_file(tmp_path, name, lines):
    p = tmp_path / name
    p.write_text("\n".join(f"line {i} " + "x" * 60 for i in range(lines)))
    return str(p)


def test_read_guard_denies_once_then_allows(hook, tmp_path):
    path = big_file(tmp_path, "app.log", 5000)
    payload = {"session_id": "s1", "tool_input": {"file_path": path}}
    first = out(hook("read_guard.py", payload))
    assert first["permissionDecision"] == "deny"
    assert "log-reader" in first["permissionDecisionReason"]
    assert "5,000 lines" in first["permissionDecisionReason"]
    assert hook("read_guard.py", payload) is None  # identical retry passes


def test_read_guard_large_code_file_goes_to_file_reader(hook, tmp_path):
    path = big_file(tmp_path, "Big.java", 3000)
    r = out(hook("read_guard.py", {"session_id": "s1", "tool_input": {"file_path": path}}))
    assert "file-reader" in r["permissionDecisionReason"]


def test_read_guard_passes_small_sliced_subagent_and_images(hook, tmp_path):
    small = big_file(tmp_path, "Small.java", 100)
    big = big_file(tmp_path, "big.log", 5000)
    img = big_file(tmp_path, "shot.png", 5000)
    assert hook("read_guard.py", {"session_id": "s", "tool_input": {"file_path": small}}) is None
    assert hook("read_guard.py", {"session_id": "s", "tool_input": {"file_path": big, "offset": 10, "limit": 50}}) is None
    assert hook("read_guard.py", {"session_id": "s", "agent_type": "model-router:log-reader",
                                  "tool_input": {"file_path": big}}) is None
    assert hook("read_guard.py", {"session_id": "s", "tool_input": {"file_path": img}}) is None
    assert hook("read_guard.py", {"session_id": "s", "tool_input": {"file_path": "/no/such/file.log"}}) is None


def test_read_guard_speed_profile_has_no_line_limit(hook, tmp_path, state):
    (state / "profile").write_text("speed\n")
    path = big_file(tmp_path, "Medium.java", 1500)  # ~105 KB, under the 256 KB speed limit
    assert hook("read_guard.py", {"session_id": "s", "tool_input": {"file_path": path}}) is None


# ---- output_compress ------------------------------------------------------

def noisy(n=2000, error_at=1234):
    lines = [f"compiling module {i}" for i in range(n)]
    lines[error_at] = "e: src/Main.kt:42:7 Unresolved reference: fooBar"
    return "\n".join(lines)


def test_compress_keeps_error_and_tail_and_saves_raw(hook, state):
    stdout = noisy()
    r = out(hook("output_compress.py", {"tool_input": {"command": "gradle build"}, "tool_response": {
        "stdout": stdout, "stderr": "", "interrupted": False, "isImage": False}}))
    new = r["updatedToolOutput"]
    assert set(new) == {"stdout", "stderr", "interrupted", "isImage"}
    assert "Unresolved reference: fooBar" in new["stdout"]
    assert "compiling module 1999" in new["stdout"] and "compiling module 0" in new["stdout"]
    assert "compiling module 700\n" not in new["stdout"]
    assert len(new["stdout"]) < len(stdout) / 5
    raw = list((state / "raw").iterdir())
    assert len(raw) == 1 and raw[0].read_text() == stdout
    assert str(raw[0]) in new["stdout"]


def test_compress_leaves_short_output_images_and_readers_alone(hook):
    resp = {"stdout": "a\nb\nc", "stderr": "", "interrupted": False, "isImage": False}
    assert hook("output_compress.py", {"tool_response": resp}) is None
    assert hook("output_compress.py", {"tool_response": {**resp, "stdout": noisy(), "isImage": True}}) is None
    assert hook("output_compress.py", {"agent_type": "model-router:log-reader",
                                       "tool_response": {**resp, "stdout": noisy()}}) is None
    assert hook("output_compress.py", {"tool_response": "plain string"}) is None


def test_compress_skips_when_most_lines_are_errors(hook):
    stdout = "\n".join(f"ERROR thing {i} failed" for i in range(500))
    assert hook("output_compress.py", {"tool_response": {"stdout": stdout, "stderr": "",
                                                         "interrupted": False, "isImage": False}}) is None


def test_compress_uses_full_text_when_claude_code_already_persisted_it(hook, tmp_path, state):
    full = noisy(4000, error_at=3500)            # the error is beyond the 30,000-character cut
    saved = tmp_path / "persisted.txt"
    saved.write_text(full)
    r = out(hook("output_compress.py", {"tool_response": {
        "stdout": full[:30000], "stderr": "", "interrupted": False, "isImage": False,
        "noOutputExpected": False, "persistedOutputPath": str(saved), "persistedOutputSize": len(full)}}))
    new = r["updatedToolOutput"]
    assert "persistedOutputPath" not in new and "persistedOutputSize" not in new
    assert new["noOutputExpected"] is False
    assert "Unresolved reference: fooBar" in new["stdout"] and "compiling module 3999" in new["stdout"]
    assert str(saved) in new["stdout"]
    assert not (state / "raw").exists()          # no second copy needed


def test_compress_caps_kept_lines_when_errors_are_everywhere(hook):
    lines = [f"compiling {i}" for i in range(6000)]
    for i in range(0, 6000, 10):
        lines[i] = f"ERROR number {i}"
    r = out(hook("output_compress.py", {"tool_response": {"stdout": "\n".join(lines), "stderr": "",
                                                         "interrupted": False, "isImage": False}}))
    text = r["updatedToolOutput"]["stdout"]
    assert text.count("\n") < 600 and "further matching lines not shown" in text
    assert "ERROR number 0" in text and "compiling 5999" in text


# ---- escalate + router ticket --------------------------------------------

def agent_result(job, status):
    return {"tool_input": {"subagent_type": job},
            "tool_response": {"content": [{"type": "text", "text": f"Found nothing.\nSTATUS: {status}"}]}}


def test_escalate_ok_is_silent_and_logged(hook, state):
    assert hook("escalate.py", agent_result("log-reader", "ok")) is None
    assert json.loads((state / "history.json").read_text()) == {"log-reader": ["ok"]}


def test_escalate_unsure_hints_next_tier_and_router_honours_ticket_once(hook, state):
    r = out(hook("escalate.py", agent_result("model-router:log-reader", "unsure")))
    assert '"sonnet"' in r["additionalContext"] and "log-reader" in r["additionalContext"]
    call = {"tool_input": {"subagent_type": "model-router:log-reader", "model": "sonnet"}}
    assert hook("agent_router.py", call) is None            # ticket lets sonnet through
    back = out(hook("agent_router.py", call))               # ticket is spent
    assert back["updatedInput"]["model"] == "haiku"


def test_expired_ticket_is_ignored(hook, state):
    (state / "tickets.json").write_text(json.dumps({"runner": {"model": "sonnet", "expires": time.time() - 1}}))
    r = out(hook("agent_router.py", {"tool_input": {"subagent_type": "runner", "model": "sonnet"}}))
    assert r["updatedInput"]["model"] == "haiku"


def test_three_misses_raise_default_tier_then_clean_window_expires_it(hook, state):
    for _ in range(2):
        r = out(hook("escalate.py", agent_result("runner", "failed")))
        assert "default is now" not in r["additionalContext"]
    r = out(hook("escalate.py", agent_result("runner", "failed")))
    assert "default is now sonnet" in r["additionalContext"]
    assert json.loads((state / "overrides.json").read_text())["runner"]["model"] == "sonnet"
    (state / "tickets.json").write_text("{}")
    r = out(hook("agent_router.py", {"tool_input": {"subagent_type": "runner"}}))
    assert r["updatedInput"]["model"] == "sonnet"
    for _ in range(20):
        assert hook("escalate.py", agent_result("runner", "ok")) is None
    assert "runner" not in json.loads((state / "overrides.json").read_text())


def test_escalate_ignores_unrouted_agents_background_launches_and_top_tier(hook):
    assert hook("escalate.py", agent_result("security-engineer", "failed")) is None
    assert hook("escalate.py", {"tool_input": {"subagent_type": "runner"},
                                "tool_response": {"status": "async_launched"}}) is None
    assert hook("escalate.py", agent_result("reviewer", "unsure")) is None


# ---- triage_hint ----------------------------------------------------------

def test_triage_hints(hook):
    def hint(p):
        r = hook("triage_hint.py", {"prompt": p})
        return r and out(r)["additionalContext"]
    assert "log-reader" in hint("why did build/server.log blow up?")
    assert "runner" in hint("run the tests for the patient module")
    assert "Explore" in hint("where is the JWT filter defined")
    assert hint("add a field to the patient DTO") is None
    assert hint("/route status") is None
