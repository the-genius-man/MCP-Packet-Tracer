"""Login prompts and logout on a device console.

Both found on a live run against a hardened lab (PT 9.2.0, `aaa authentication
login CONSOLE local`, `login block-for 120 attempts 3 within 60`):

- `pt_cli(commands=["", "show ip interface brief"])` typed the show command as
  the answer to `Username:`. A few of those lock the console for two minutes.
- `exit` logs the console out and no prompt comes back, so it waited out its
  whole timeout and was reported as TIMEOUT.
"""

from __future__ import annotations

import json

from src.packet_tracer_mcp.infrastructure.execution.console_session import (
    DONE, LOGOUT, QUESTION, ST_OK, ST_QUESTION, WAIT,
    build_run_js, classify_tail, format_run, is_login_prompt, run_commands,
)

from tests._pt_js import requires_node, run_pt_js


def snap(i, out, prompt="Router#", done=False, mode="enable", frm=100):
    return {"i": i, "from": frm, "len": frm + len(out), "out": out, "cut": False,
            "prompt": prompt, "mode": mode, "done": done}


def run_reply(*snaps, host=False, primed=()):
    return json.dumps({"ok": True, "host": host, "primed": list(primed), "results": list(snaps)})


def poll_reply(out, prompt="Router#", mode="enable", frm=100):
    d = snap(0, out, prompt, mode=mode, frm=frm)
    d.pop("i")
    d["ok"] = True
    return json.dumps(d)


class Script:
    def __init__(self, replies):
        self.replies = list(replies)
        self.sent: list[str] = []

    def __call__(self, js, timeout):
        self.sent.append(js)
        if not self.replies:
            raise AssertionError(f"unexpected extra call: {js[:120]}")
        return self.replies.pop(0)


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, seconds):
        self.t += seconds


# ---------------------------------------------------------------------------
# Login prompts
# ---------------------------------------------------------------------------

def test_is_login_prompt():
    assert is_login_prompt("Username: ")
    assert is_login_prompt("\n% Login invalid\n\nUsername:")
    assert is_login_prompt("login:")
    assert not is_login_prompt("Password: ")
    assert not is_login_prompt("HQ-RTR1#")
    assert not is_login_prompt("")


def test_guard_stops_when_a_command_raises_a_login_prompt():
    """["", "show ..."]: Enter wakes a logged-out console, which asks Username:.
    The show command must NOT be typed as the username."""
    script = Script([run_reply(snap(0, "\n\nUsername: ", prompt="Username: ", mode="logout"))])
    run = run_commands(script, "HQ-RTR1", ["", "show ip interface brief"], guard_login=True)
    assert len(script.sent) == 1, "the second command must not reach PT"
    assert [r.status for r in run.results] == [ST_QUESTION]
    assert not run.ok
    assert "login" in run.error.lower() and "show ip interface brief" in run.error
    text = format_run(run, "CLI")
    assert "login=True" in text


def test_guard_allows_the_answers_when_login_is_enabled():
    """Without the guard (login=True on the tool) the list answers the prompts, as before."""
    script = Script([
        run_reply(snap(0, "\n\nUsername: ", prompt="Username: ", mode="logout")),
        run_reply(snap(1, "netadmin\nPassword: ", prompt="Password: ", mode="logout")),
        run_reply(snap(2, "\n\nHQ-RTR1>", prompt="HQ-RTR1>", mode="user", done=True)),
    ])
    run = run_commands(script, "HQ-RTR1", ["", "netadmin", "secret"], guard_login=False)
    assert run.ok and len(run.results) == 3


def test_guard_leaves_a_password_question_raised_by_a_command_alone():
    """`enable` then its password is ordinary use and needs no opt-in."""
    script = Script([
        run_reply(snap(0, "enable\nPassword: ", prompt="Password: ", mode="user")),
        run_reply(snap(1, "\nHQ-RTR1#", prompt="HQ-RTR1#", done=True)),
    ])
    run = run_commands(script, "HQ-RTR1", ["enable", "secret"], guard_login=True)
    assert run.ok and [r.status for r in run.results] == [ST_QUESTION, ST_OK]


def test_guard_stops_after_a_wrong_password_brings_the_login_back():
    script = Script([
        run_reply(snap(0, "enable\nPassword: ", prompt="Password: ", mode="user")),
        run_reply(snap(1, "\n% Login invalid\n\nUsername: ", prompt="Username: ", mode="logout")),
    ])
    run = run_commands(script, "HQ-RTR1", ["enable", "wrong", "show version"], guard_login=True)
    assert len(script.sent) == 2
    assert not run.ok and "show version" in run.error


def test_guard_reports_a_console_that_starts_at_a_login_prompt():
    """PT answers `login_prompt` when the console already sits at Username:/Password:
    before the first command: nothing was typed."""
    script = Script([json.dumps({"ok": False, "error": "login_prompt", "prompt": "Username: "})])
    run = run_commands(script, "HQ-RTR1", ["show version"], guard_login=True)
    assert not run.ok and run.results == []
    assert "Username:" in run.error and "login=True" in run.error


def test_run_js_carries_the_guard_only_when_asked():
    guarded = build_run_js("R1", ["show version"], 0, guard_login=True)
    plain = build_run_js("R1", ["show version"], 0)
    later = build_run_js("R1", ["a", "b"], 1, guard_login=True)
    assert "login_prompt" in guarded
    assert "login_prompt" not in plain
    # The check belongs to the start of a call; later batches follow a command.
    assert "login_prompt" not in later


_FAKE_PT = """
var __out = %s; var __prompt = %s; var __typed = [];
var ipc = { network: function(){ return { getDevice: function(n){ return {
  getCommandLine: function(){ return {
    getOutput: function(){ return __out; },
    getPrompt: function(){ return __prompt; },
    getMode: function(){ return 'logout'; },
    enterCommand: function(c){ __typed.push(c); __out += c + '\\nRouter#'; __prompt = 'Router#'; },
    enterChar: function(){}
  }; }
}; } }; } };
"""


@requires_node
def test_guard_js_types_nothing_at_a_login_prompt(tmp_path):
    setup = _FAKE_PT % (json.dumps("...\n\nUser Access Verification\n\nUsername: "),
                        json.dumps("Username: "))
    js = build_run_js("R1", ["show version"], 0, guard_login=True)
    reports = run_pt_js(js + "\nreportResult(JSON.stringify(__typed));", setup, tmp_path)
    reply = json.loads(reports[0])
    assert reply["ok"] is False and reply["error"] == "login_prompt"
    assert "Username" in reply["prompt"]
    assert json.loads(reports[1]) == [], "nothing may be typed at a login prompt"


@requires_node
def test_guard_js_lets_a_normal_prompt_through(tmp_path):
    setup = _FAKE_PT % (json.dumps("...\nRouter#"), json.dumps("Router#"))
    js = build_run_js("R1", ["show version"], 0, guard_login=True)
    reports = run_pt_js(js + "\nreportResult(JSON.stringify(__typed));", setup, tmp_path)
    reply = json.loads(reports[0])
    assert reply["ok"] is True and len(reply["results"]) == 1
    assert json.loads(reports[1]) == ["show version"]


@requires_node
def test_guard_js_blocks_a_password_prompt_left_by_an_earlier_call(tmp_path):
    setup = _FAKE_PT % (json.dumps("enable\nPassword: "), json.dumps("Password: "))
    js = build_run_js("R1", ["show version"], 0, guard_login=True)
    reports = run_pt_js(js + "\nreportResult(JSON.stringify(__typed));", setup, tmp_path)
    assert json.loads(reports[0])["error"] == "login_prompt"
    assert json.loads(reports[1]) == []


# ---------------------------------------------------------------------------
# Logout
# ---------------------------------------------------------------------------

_LOGOUT = ("exit\nHQ-RTR1 con0 is now available\n\n\n\n\nPress RETURN to get started.\n\n\n\n")
_LOGOUT_THEN_LOG = _LOGOUT + (
    "23:44:53: %OSPF-5-ADJCHG: Process 1, Nbr 10.255.0.11 on GigabitEthernet0/0/1 "
    "from LOADING to FULL, Loading Done\n")


def test_classify_tail_sees_a_logout():
    assert classify_tail(_LOGOUT, "") == LOGOUT
    # An async log line printed after the banner does not hide it (seen live).
    assert classify_tail(_LOGOUT_THEN_LOG, "") == LOGOUT


def test_classify_tail_other_states_unchanged():
    assert classify_tail("show clock\n*0:1:2.3 UTC\nRouter#", "Router#") == DONE
    assert classify_tail("enable\nPassword: ", "Password: ") == QUESTION
    assert classify_tail("ping 10.0.0.1\nType escape sequence", "Router#") == WAIT


def test_exit_that_logs_out_is_ok_at_once():
    clock = FakeClock()
    script = Script([run_reply(snap(0, _LOGOUT_THEN_LOG, prompt="", mode="logout"))])
    run = run_commands(script, "HQ-RTR1", ["exit"], timeout=30.0,
                       clock=clock, sleep=clock.sleep)
    assert len(script.sent) == 1, "no polling and no abort key once the banner is there"
    assert clock.t == 0.0
    assert run.ok and run.results[0].status == ST_OK
    assert "logged out" in run.results[0].note


def test_logout_seen_while_polling():
    clock = FakeClock()
    script = Script([
        run_reply(snap(0, "exit\n", prompt="", mode="logout")),
        poll_reply(_LOGOUT, prompt="", mode="logout"),
    ])
    run = run_commands(script, "HQ-RTR1", ["exit"], timeout=30.0,
                       clock=clock, sleep=clock.sleep)
    assert run.results[0].status == ST_OK
    assert clock.t < 5.0


# ---------------------------------------------------------------------------
# The tools: guarded unless login=True
# ---------------------------------------------------------------------------

from tests.test_device_panel import FakePresenter, _tools  # noqa: E402


def test_pt_cli_guards_login_prompts_by_default(tmp_path):
    reply = json.dumps({"ok": False, "error": "login_prompt", "prompt": "Username: "})
    call, sent, _ = _tools(tmp_path, FakePresenter(), send=lambda js: reply)
    out = call("pt_cli", device="HQ-RTR1", commands=["show version"])
    assert "login_prompt" in sent[0]
    assert "nothing was typed" in out and "login=True" in out


def test_pt_cli_with_login_true_types_the_answers(tmp_path):
    reply = run_reply(snap(0, "\nHQ-RTR1>", prompt="HQ-RTR1>", mode="user", done=True),
                      snap(1, "\nHQ-RTR1>", prompt="HQ-RTR1>", mode="user", done=True))
    call, sent, _ = _tools(tmp_path, FakePresenter(), send=lambda js: reply)
    call("pt_cli", device="HQ-RTR1", commands=["netadmin", "secret"], login=True)
    assert "login_prompt" not in sent[0]
