#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.14"
# dependencies = []
# ///
"""Collect native RunPlayerMove observations; this is not certification."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess

CASES = (
    "basic",
    "zero",
    "split",
    "maximum",
    "nested-pre",
    "nested-pm",
    "replace",
    "queued-map",
    "sync-map",
)
MAX_LOG = 4 * 1024 * 1024
MAX_EVENTS = 256


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate event field")
        result[key] = value
    return result


def finite_json(_):
    raise ValueError("nonfinite JSON")


def analyze(case, returncode, data):
    if case not in CASES:
        raise ValueError("unknown movement case")
    result = {
        "execution": "INCOMPLETE",
        "observation": "NOT_ESTABLISHED",
        "errors": [],
        "events": [],
    }
    errors, events = result["errors"], result["events"]
    if returncode != 0:
        result["execution"] = "CRASHED" if returncode < 0 else "ERROR"
        errors.append(f"server exited {returncode}; inspect the preserved log")
    try:
        if len(data) > MAX_LOG:
            raise ValueError("log exceeded analysis limit")
        for line in data.splitlines():
            if not line.startswith(b"MOVE_EVENT "):
                continue
            event = json.loads(
                line[len(b"MOVE_EVENT ") :],
                object_pairs_hook=unique_fields,
                parse_constant=finite_json,
            )
            if not isinstance(event, dict) or not isinstance(event.get("event"), str):
                raise ValueError("malformed event")
            if event["event"] not in {
                "map_activate",
                "map_deactivate",
                "begin",
                "returned",
                "cmd_start",
                "cmd_end",
                "prethink",
                "postthink",
                "pm_move",
                "command_reentry",
                "nested_begin",
                "nested_return",
                "replacement",
                "movement_arena",
                "disconnect",
                "failure",
                "map_request",
                "map_execute_returned",
                "callback_after_retirement",
            }:
                raise ValueError("unknown movement event")
            events.append(event)
            if len(events) > MAX_EVENTS:
                raise ValueError("event budget exceeded")
    except (ValueError, UnicodeError) as error:
        errors.append(str(error))
        return result
    if returncode != 0:
        return result
    begins = [event for event in events if event["event"] == "begin"]
    returned = [event for event in events if event["event"] == "returned"]
    if len(begins) != 1 or len(returned) != 1:
        errors.append("one begin and one returned observation are required")
        return result
    begin, end = begins[0], returned[0]
    begin_index, end_index = events.index(begin), events.index(end)
    outside_call = {"map_activate", "map_deactivate", "disconnect", "failure"}
    if begin_index >= end_index or any(
        event["event"] not in outside_call
        for event in events[:begin_index] + events[end_index + 1 :]
    ):
        errors.append("movement callbacks must occur between begin and returned")
    lifecycle = [
        event
        for event in events[begin_index + 1 : end_index]
        if event["event"] in {"map_activate", "map_deactivate"}
    ]
    retired = any(event["event"] == "map_deactivate" for event in lifecycle)
    reactivated = any(
        event["event"] == "map_activate" and event.get("value") == 2
        for event in lifecycle
    )
    if (end.get("map_changed") is False and lifecycle) or (
        end.get("map_changed") is True and not (retired and reactivated)
    ):
        errors.append("returned map identity contradicts the lifecycle observations")
    if (
        type(begin.get("schema_version")) is not int
        or begin["schema_version"] != 1
        or begin.get("case") != case
    ):
        errors.append("unsupported protocol or mismatched case")
    slot, user = begin.get("slot"), begin.get("user")
    if (
        type(slot) is not int
        or slot not in (1, 2)
        or type(user) is not int
        or user <= 0
        or begin.get("msec") != {"zero": 0, "split": 101, "maximum": 255}.get(case, 20)
        or end.get("map_changed") is False
        and (
            end.get("slot") != slot
            or end.get("user_before") != user
            or type(end.get("user_now")) is not int
            or end["user_now"] <= 0
        )
    ):
        errors.append("missing or inconsistent call identity/input")
    if not any(
        event["event"] == "map_activate" and event.get("value") == 1
        for event in events[: events.index(begin)]
    ):
        errors.append("missing initial map activation")
    if any(event["event"] == "failure" for event in events):
        errors.append("native fixture reported a failure")
    if errors:
        return result
    if end.get("globals_restored") is not True:
        errors.append("Metamod result globals were not restored")
    starts = [event for event in events if event["event"] == "cmd_start"]
    primary = [event for event in starts if event.get("slot") == begin.get("slot")]
    durations = {"zero": [0], "split": [50, 50], "maximum": [31] * 8}.get(case, [20])
    if [event.get("msec") for event in primary] != durations:
        errors.append("unexpected command durations or missing command callbacks")
    nested = case in {"nested-pre", "nested-pm"}
    if len(starts) != len(durations) + int(nested):
        errors.append("unexpected number of command callbacks")
    for event in starts:
        outer = event.get("slot") == begin.get("slot")
        if not outer and (not nested or event.get("slot") != 3 - slot):
            errors.append("unexpected nested player slot")
        expected = (
            {"angles": [12, 34, 0], "forward": 123, "side": -45, "up": 6, "buttons": 9}
            if outer
            else {
                "angles": [3, 4, 5],
                "forward": 17,
                "side": 19,
                "up": 23,
                "buttons": 2,
            }
        )
        if (
            any(event.get(key) != value for key, value in expected.items())
            or event.get("zero_fields") != 1
        ):
            errors.append("native command fields did not match the submitted input")
        impulse = 7 if outer and event is primary[0] else 0 if outer else 3
        if event.get("impulse") != impulse or (not outer and event.get("msec") != 10):
            errors.append("unexpected impulse or nested command duration")
    for event in events:
        if event["event"] == "pm_move":
            expected_angles = [12, 34, 0] if event.get("slot") == slot else [3, 4, 5]
            if (
                event.get("angles") != expected_angles
                or event.get("command_angles") != expected_angles
            ):
                errors.append(
                    "copied command/angle values changed after caller-buffer mutation"
                )
    # Correlate callbacks and console reentry with the live command stack.
    stack = []
    order = ("prethink", "pm_move", "postthink", "cmd_end")
    nested_open, nested_complete = False, False
    nested_phase = "cmd_start" if case == "nested-pre" else "pm_move"
    nested_step = 0 if case == "nested-pre" else 2
    for event in events:
        name = event["event"]
        if name == "cmd_start":
            if stack and (not nested_open or len(stack) != 1):
                errors.append("nested command is outside its native call markers")
            stack.append([event.get("slot"), 0, False])
        elif name == "command_reentry":
            if not stack or stack[-1][1] != 0 or stack[-1][2]:
                errors.append("console reentry must occur once inside CmdStart")
            else:
                stack[-1][2] = True
        elif name in {"nested_begin", "nested_return"}:
            if (
                not nested
                or len(stack) != 1
                or stack[-1] != [slot, nested_step, True]
                or event.get("phase") != nested_phase
            ):
                errors.append("nested movement marker has the wrong callback phase")
            if name == "nested_begin":
                if nested_open:
                    errors.append("nested movement already open")
                nested_open, nested_complete = True, False
            else:
                if not nested_open or not nested_complete:
                    errors.append("nested return precedes its completed command")
                nested_open = False
        elif name in order:
            if not stack or stack[-1] != [event.get("slot"), order.index(name), True]:
                errors.append("unexpected GameDLL callback order or owner")
                break
            if nested_open and len(stack) == 1:
                errors.append("outer callbacks resumed before nested return")
            if name == "cmd_end":
                stack.pop()
                if stack:
                    nested_complete = True
            else:
                stack[-1][1] += 1
        elif name == "returned" and stack:
            errors.append("native call returned before command callbacks completed")
    if stack or nested_open:
        errors.append("incomplete GameDLL callback sequence")
    marks = [event for event in events if event["event"] == "command_reentry"]
    if len(marks) != len(starts) or any(event.get("value") != 1 for event in marks):
        errors.append("command callback did not reenter the active native call")
    if nested:
        phase = "cmd_start" if case == "nested-pre" else "pm_move"
        for name in ("nested_begin", "nested_return"):
            records = [event for event in events if event["event"] == name]
            if len(records) != 1 or records[0].get("phase") != phase:
                errors.append("missing nested-call evidence")
    if case == "replace":
        records = [event for event in events if event["event"] == "replacement"]
        if (
            len(records) != 1
            or records[0].get("slot") != slot
            or records[0].get("old_user") != user
            or records[0].get("new_user") != end.get("user_now")
            or end.get("user_now") == user
        ):
            errors.append("missing or inconsistent replacement evidence")
    if case == "sync-map" and end.get("map_changed") is not True:
        errors.append("synchronous transition was not observed")
    if errors:
        return result
    result["execution"] = "COMPLETED"
    if end.get("map_changed") is True:
        result["observation"] = "MAP_RETIRED_DURING_CALL"
    elif end.get("map_changed") is not False:
        errors.append("missing map identity observation")
    elif end.get("user_before") != end.get("user_now"):
        if case != "replace" or end.get("velocity") != [123, -45, 6]:
            errors.append("unexpected client replacement observation")
        else:
            result["observation"] = "REPLACEMENT_RECEIVED_OLD_INPUT"
    else:
        slot = begin.get("slot")
        expected_origin = [100 + slot, 200 + slot, 300 + slot]
        if end.get("origin") != expected_origin or end.get("velocity") != [123, -45, 6]:
            if case == "nested-pm" and any(
                event["event"] == "movement_arena"
                and event.get("outer_slot") != event.get("slot_now")
                for event in events
            ):
                result["observation"] = "NESTED_MOVEMENT_INTERFERENCE"
            else:
                errors.append("unexpected movement output")
        else:
            result["observation"] = "INPUT_AND_ORDER_CONFIRMED"
    if case == "queued-map":
        returned_index = events.index(end)
        later = events[returned_index + 1 :]
        if not any(event["event"] == "map_deactivate" for event in later) or not any(
            event["event"] == "map_activate" and event.get("value") == 2
            for event in later
        ):
            errors.append("queued map transition did not complete after return")
    if errors:
        result["execution"] = "INCOMPLETE"
        result["observation"] = "NOT_ESTABLISHED"
    return result


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def stage_server(source, probe, game, stage):
    if not source.is_dir() or source.is_symlink():
        raise ValueError(f"not a source installation directory: {source}")
    for root, dirs, files in os.walk(source, followlinks=False):
        for name in dirs + files:
            path = Path(root) / name
            if not (
                stat.S_ISREG(path.lstat().st_mode) or stat.S_ISDIR(path.lstat().st_mode)
            ):
                raise ValueError(f"source contains a link or special file: {path}")
    shutil.copytree(source, stage)
    addon = stage / "ricochet/addons/mm_move"
    addon.mkdir(parents=True)
    shutil.copy2(probe, addon / "probe.so")
    shutil.copy2(game, stage / "ricochet/dlls/movement_game.so")
    (addon / "plugins.ini").write_text("linux addons/mm_move/probe.so\n")
    (addon / "config.ini").write_text(
        "gamedll dlls/movement_game.so\nplugins_file addons/mm_move/plugins.ini\n"
    )
    manager = stage / "ricochet/addons/classic/dlls/metamod.so"
    shutil.copy2(manager.with_name("metamod_i386.so"), manager)
    liblist = stage / "ricochet/liblist.gam"
    content, count = re.subn(
        r"^gamedll_linux[ \t]+.*$",
        'gamedll_linux "addons/classic/dlls/metamod.so"',
        liblist.read_text(),
        flags=re.M,
    )
    if count != 1:
        raise ValueError("expected one gamedll_linux entry")
    liblist.write_text(content)
    return manager


def wait_for_exit(process, timeout):
    """Reap the isolated child even when waiting is interrupted."""
    timed_out = False
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
    return process.returncode, timed_out


def run(base, probe, game, output, engines, cases):
    import resource

    if output == base or base in output.parents:
        raise ValueError("output must be outside source installations")
    output.mkdir()
    rows = []
    for engine in engines:
        stage = output / engine
        manager = stage_server(base / engine, probe, game, stage)
        components = [
            stage / "hlds_linux",
            stage / "engine_i486.so",
            manager,
            stage / "ricochet/dlls/movement_game.so",
            stage / "ricochet/addons/mm_move/probe.so",
        ]
        hashes = {
            path.relative_to(stage).as_posix(): digest(path) for path in components
        }
        for case in cases:
            log = output / f"{engine}-{case}.log"
            argv = [
                "./hlds_linux",
                "-console",
                "-insecure",
                "-nomaster",
                "-game",
                "ricochet",
                "-ip",
                "127.0.0.1",
                "-port",
                "27057",
                "+ip",
                "127.0.0.1",
                "+sv_lan",
                "1",
                "+maxplayers",
                "2",
                "+deathmatch",
                "1",
                "+localinfo",
                "mm_configfile",
                "addons/mm_move/config.ini",
                "+localinfo",
                "mm_pluginsfile",
                "addons/mm_move/plugins.ini",
                "+localinfo",
                "mm_gamedll",
                "dlls/movement_game.so",
                "+map",
                "rc_arena",
            ]
            metadata = {
                "argv": argv,
                "environment": {
                    "LD_LIBRARY_PATH": str(stage),
                    "METAMOD_MOVE_PROBE": case,
                },
                "sha256": hashes,
            }
            (output / f"{engine}-{case}.launch.json").write_text(
                json.dumps(metadata, indent=2) + "\n"
            )

            def no_core():
                resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

            with log.open("wb") as stream:
                process = subprocess.Popen(
                    argv,
                    cwd=stage,
                    stdin=subprocess.DEVNULL,
                    stdout=stream,
                    stderr=subprocess.STDOUT,
                    env={**os.environ, **metadata["environment"]},
                    preexec_fn=no_core,
                )
                try:
                    code, timed_out = wait_for_exit(process, 35)
                finally:
                    (output / f"{engine}-{case}.exit").write_text(
                        f"exit_status={process.returncode}\n"
                    )
            with log.open("rb") as stream:
                data = stream.read(MAX_LOG + 1)
            result = analyze(case, code, data)
            if timed_out:
                result.update(execution="TIMEOUT", observation="NOT_ESTABLISHED")
            rows.append(
                {
                    "engine": engine,
                    "case": case,
                    "exit_status": code,
                    **result,
                    "log": log.name,
                    "log_sha256": digest(log),
                    "components_sha256": hashes,
                }
            )
            (output / "observations.json").write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "scope": "Native fixture observations; not compatibility or memory-safety certification",
                        "instrumentation": "none",
                        "runs": rows,
                    },
                    indent=2,
                )
                + "\n"
            )
            print(
                f"{engine} {case}: {result['execution']} / {result['observation']} (exit {code})",
                flush=True,
            )
    return (
        0
        if all(
            row["execution"] == "COMPLETED"
            and row["observation"] == "INPUT_AND_ORDER_CONFIRMED"
            for row in rows
        )
        else 1
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("saved_installs", type=Path)
    parser.add_argument("probe", type=Path)
    parser.add_argument("gamedll", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--engine", action="append", choices=("linux-hlds", "linux-rehlds")
    )
    parser.add_argument("--case", action="append", choices=CASES)
    args = parser.parse_args()
    raise SystemExit(
        run(
            *(
                path.resolve()
                for path in (args.saved_installs, args.probe, args.gamedll, args.output)
            ),
            tuple(dict.fromkeys(args.engine or ("linux-hlds", "linux-rehlds"))),
            tuple(dict.fromkeys(args.case or CASES)),
        )
    )
