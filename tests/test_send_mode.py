"""The send-mode action (.github/actions/send-mode/send-mode.sh) gives each pipeline the arguments its workflow
built by hand on 2026-11-29, for every event and input that workflow handled. The command here prints its args."""
import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".github" / "actions" / "send-mode" / "send-mode.sh"
PRINT = 'printf "<%s>" "$@"'


def run(tmp_path, **env):
    out = tmp_path / "out"
    out.write_text("")
    e = {"PATH": os.environ["PATH"], "GITHUB_OUTPUT": str(out), "RUN": PRINT, "RUNNER_TEMP": str(tmp_path)}
    e.update({k.upper(): v for k, v in env.items()})
    p = subprocess.run(["bash", str(SCRIPT)], env=e, capture_output=True, text=True)
    outputs = dict(line.split("=", 1) for line in out.read_text().splitlines())
    args = p.stdout.splitlines()[-1] if p.stdout.strip() else ""
    return p.returncode, args, outputs, p.stdout + p.stderr


def args(tmp_path, **env):
    rc, a, o, log = run(tmp_path, **env)
    assert rc == 0, log
    return a if a.startswith("<") else ""


# dod, usaspending, opm, cba, sf133, eeoc, usajobs, tracker, boards, congress, federal-register, oira (the standard)
def test_standard(tmp_path):
    assert args(tmp_path, event="schedule", send_enabled="true") == "<--mode><send>"
    assert args(tmp_path, event="schedule", send_enabled="") == "<--mode><draft>"
    assert args(tmp_path, event="workflow_run", send_enabled="true") == "<--mode><send>"      # oira, sf133
    assert args(tmp_path, event="workflow_dispatch", example="true", preview_to="a@b.c") == \
        "<--mode><draft><--example><--preview-to><a@b.c>"
    assert args(tmp_path, event="workflow_dispatch", example="false", mode="draft") == "<--mode><draft>"
    assert args(tmp_path, event="workflow_dispatch", example="false", mode="send", send_enabled="") == "<--mode><send>"
    assert args(tmp_path, event="workflow_dispatch", mode="") == "<--mode><dry-run>"          # eeoc's || 'dry-run'
    rc, _, _, log = run(tmp_path, event="workflow_dispatch", example="true", preview_to="")
    assert rc == 1 and "PREVIEW_TO secret not set" in log


def test_example_overrides_mode_and_scheduled_ignores_inputs(tmp_path):
    assert args(tmp_path, event="workflow_dispatch", example="true", mode="send", preview_to="a@b.c").startswith("<--mode><draft><--example>")
    assert args(tmp_path, event="schedule", example="", mode="", send_enabled="true") == "<--mode><send>"


def test_scheduled_dispatch_acts_as_the_schedule(tmp_path):
    # the newsletter-cron Worker dispatches with scheduled true: the same arguments as the scheduled run, whatever
    # the dispatch's mode and example defaults say
    for ex in (dict(), dict(scheduled_args="--save-state"), dict(scheduled_args="--scheduled", example_args="--example")):
        for se in ("true", ""):
            want = args(tmp_path, event="schedule", send_enabled=se, **ex)
            assert args(tmp_path, event="workflow_dispatch", scheduled="true", send_enabled=se, **ex) == want
            assert args(tmp_path, event="workflow_dispatch", scheduled="true", send_enabled=se, mode="dry-run",
                        example="false", **ex) == want
    rc, _, _, log = run(tmp_path, event="workflow_dispatch", scheduled="true", send_enabled="true")
    assert "acting as the scheduled run" in log
    # off (empty or "false") changes nothing
    assert args(tmp_path, event="workflow_dispatch", scheduled="false", mode="draft") == "<--mode><draft>"
    assert args(tmp_path, event="workflow_dispatch", scheduled="", send_enabled="true") == "<--mode><dry-run>"


def test_boards_skips_a_dry_run(tmp_path):
    rc, a, o, log = run(tmp_path, event="workflow_dispatch", mode="dry-run", skip_dry_run="true")
    assert rc == 0 and o["skip"] == "true" and o["mode"] == "skip" and "dry run: nothing sent" in log and "<" not in a


def test_extra_args(tmp_path):
    # congress-ai: --save-state on every scheduled run and on a manual send
    c = dict(scheduled_args="--save-state", manual_send_args="--save-state")
    assert args(tmp_path, event="schedule", send_enabled="", **c) == "<--mode><draft><--save-state>"
    assert args(tmp_path, event="workflow_dispatch", mode="send", **c) == "<--mode><send><--save-state>"
    assert args(tmp_path, event="workflow_dispatch", mode="draft", **c) == "<--mode><draft>"
    # oira: --scheduled; federal-register: --open-issues
    assert args(tmp_path, event="workflow_run", send_enabled="true", scheduled_args="--scheduled") == "<--mode><send><--scheduled>"
    assert args(tmp_path, event="schedule", scheduled_args="--open-issues") == "<--mode><draft><--open-issues>"


def test_data_story_template(tmp_path):
    t = dict(example_args="--example", scheduled_args="--scheduled --log-exploration --open-issues")
    assert args(tmp_path, event="schedule", send_enabled="true", **t) == \
        "<--mode><send><--scheduled><--log-exploration><--open-issues>"
    assert args(tmp_path, event="workflow_dispatch", example="true", preview_to="a@b.c", **t) == "<--example><--preview-to><a@b.c>"
    assert args(tmp_path, event="workflow_dispatch", example="false", mode="dry-run", **t) == "<--mode><dry-run>"


def test_ota_watch_and_reg_comments(tmp_path):
    o = dict(example_args="--example", preview_required="false", default_mode="draft", skip_if_unconfigured="true")
    key = dict(buttondown_api_key="k")
    assert args(tmp_path, event="schedule", send_enabled="true", **o, **key) == "<--mode><send>"
    assert args(tmp_path, event="schedule", send_enabled="", **o, **key) == "<--mode><draft>"
    assert args(tmp_path, event="workflow_dispatch", example="false", **o, **key) == "<--mode><draft>"
    assert args(tmp_path, event="workflow_dispatch", example="true", preview_to="a@b.c", **o) == "<--example><--preview-to><a@b.c>"
    rc, a, out, log = run(tmp_path, event="workflow_dispatch", example="true", preview_to="", **o)
    assert rc == 0 and a == "<--example>" and "gets no test copy" in log
    rc, a, out, log = run(tmp_path, event="schedule", send_enabled="", **o)                     # no key: not set up yet
    assert rc == 0 and out["skip"] == "true" and "not set up yet" in log
    assert args(tmp_path, event="schedule", send_enabled="true", **o) == "<--mode><send>"       # SEND_ENABLED, no key: runs (and fails in topic-mail)


def test_federal_solicitations(tmp_path):
    # its step runs on schedule or a publish dispatch: RFP_EMAIL_SEND=true -> --send, else no flag (a draft)
    s = dict(automatic_events="schedule workflow_dispatch", send_args="--send", draft_args="none")
    assert args(tmp_path, event="schedule", send_enabled="true", **s) == "<--send>"
    assert args(tmp_path, event="workflow_dispatch", send_enabled="", **s) == "<>"   # printf with no arguments


def test_held_send(tmp_path):
    rc, _, o, log = run(tmp_path, event="schedule", run='bash -c "exit 3"')
    assert rc == 3 and o["held"] == "true" and "HELD" in log
    rc, _, o, _ = run(tmp_path, event="schedule", run='bash -c "exit 3"', on_held="continue")
    assert rc == 0 and o["held"] == "true"
    rc, _, o, _ = run(tmp_path, event="schedule", run='bash -c "exit 2"')                                  # argparse usage error, not held
    assert rc == 2 and o["held"] == "false"
    rc, _, o, _ = run(tmp_path, event="schedule", run='bash -c "exit 2"', held_exit="2", on_held="continue")
    assert rc == 0 and o["held"] == "true"
    rc, _, o, _ = run(tmp_path, event="schedule", run="false | true")                           # pipefail
    assert rc == 1


def test_args_placement_and_args_file(tmp_path):
    assert args(tmp_path, event="schedule", run='printf "<%s>" "$@" --out out') == "<--mode><draft><--out><out>"
    assert args(tmp_path, event="schedule", run='TOPIC="a b"; printf "<%s>" --topic "$TOPIC"') == "<--topic><a b><--mode><draft>"
    rc, _, o, _ = run(tmp_path, event="workflow_dispatch", example="true", preview_to="x y@z", run="")
    assert rc == 0 and Path(o["args_file"]).read_bytes().split(b"\0")[:-1] == \
        [b"--mode", b"draft", b"--example", b"--preview-to", b"x y@z"]


def test_action_passes_every_input_to_the_script():
    action = yaml.safe_load((SCRIPT.parent / "action.yml").read_text())
    env = action["runs"]["steps"][0]["env"]
    src = SCRIPT.read_text()
    for name in action["inputs"]:
        var = {"preview-to": "PREVIEW_TO_INPUT", "run": "RUN"}.get(name, name.upper().replace("-", "_"))
        assert env[var] == "${{ inputs.%s }}" % name, name
        assert var.replace("_INPUT", "") in src, var


def test_notify_workflow_skips_only_test_dispatches():
    wf = yaml.safe_load((ROOT / ".github" / "workflows" / "notify.yml").read_text())
    assert list(wf[True]) == ["workflow_call"]
    cond = " ".join(wf["jobs"]["notify"]["if"].split())
    assert cond == ("(inputs.result == 'failure' || inputs.result == 'cancelled' || inputs.result == 'success') && (inputs.scheduled || "
                    "!(github.event_name == 'workflow_dispatch' && (inputs.example || inputs.mode == 'dry-run' || inputs.test)))")
    steps = wf["jobs"]["notify"]["steps"]
    # failure/cancelled opens or comments; success only closes the open issue with exactly this title
    assert [s["if"] for s in steps] == ["${{ inputs.result != 'success' }}", "${{ inputs.result == 'success' }}"]
    assert "gh issue close" in steps[1]["run"] and "select(.title==env.TITLE)" in steps[1]["run"]
    assert wf[True]["workflow_call"]["inputs"]["scheduled"] == {
        "description": wf[True]["workflow_call"]["inputs"]["scheduled"]["description"], "type": "boolean", "default": False}
    assert wf["jobs"]["notify"]["permissions"] == {"issues": "write"}
