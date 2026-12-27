# /// script
# requires-python = ">=3.14"
# dependencies = []
# ///
"""Synthetic transcript tests, not live engine evidence."""

import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

SPEC = importlib.util.spec_from_file_location(
    "movement_probe", Path(__file__).resolve().parents[1] / "fake-client/movement.py"
)
movement = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(movement)


class MovementTests(unittest.TestCase):
    def test_digest_matches_sha256_for_empty_and_chunked_files(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "payload"
            for payload in (b"", b"movement" * (256 * 1024)):
                with self.subTest(size=len(payload)):
                    path.write_bytes(payload)
                    self.assertEqual(
                        movement.digest(path), hashlib.sha256(payload).hexdigest()
                    )

    def test_zero_exit_without_observations_is_incomplete(self):
        result = movement.analyze("basic", 0, b"")
        self.assertEqual(result["execution"], "INCOMPLETE")
        self.assertNotEqual(result["observation"], "INPUT_AND_ORDER_CONFIRMED")

    @staticmethod
    def transcript(events):
        return b"".join(
            b"MOVE_EVENT " + json.dumps(event).encode() + b"\n" for event in events
        )

    @staticmethod
    def basic():
        return [
            {"event": "map_activate", "value": 1},
            {
                "event": "begin",
                "schema_version": 1,
                "case": "basic",
                "slot": 1,
                "user": 11,
                "msec": 20,
            },
            {
                "event": "cmd_start",
                "slot": 1,
                "msec": 20,
                "angles": [12, 34, 0],
                "forward": 123,
                "side": -45,
                "up": 6,
                "buttons": 9,
                "impulse": 7,
                "zero_fields": 1,
            },
            {"event": "command_reentry", "value": 1},
            {"event": "prethink", "slot": 1},
            {
                "event": "pm_move",
                "slot": 1,
                "angles": [12, 34, 0],
                "command_angles": [12, 34, 0],
            },
            {"event": "postthink", "slot": 1},
            {"event": "cmd_end", "slot": 1},
            {
                "event": "returned",
                "map_changed": False,
                "slot": 1,
                "user_before": 11,
                "user_now": 11,
                "origin": [101, 201, 301],
                "velocity": [123, -45, 6],
                "globals_restored": True,
            },
        ]

    def test_completed_input_requires_correlated_callback_evidence(self):
        result = movement.analyze("basic", 0, self.transcript(self.basic()))
        self.assertEqual(result["execution"], "COMPLETED")
        self.assertEqual(result["observation"], "INPUT_AND_ORDER_CONFIRMED")
        self.assertEqual(result["errors"], [])

    def test_missing_duplicate_malformed_or_changed_evidence_is_incomplete(self):
        examples = [
            self.basic()[1:],
            self.basic()[:-1],
            self.basic() + [self.basic()[-1]],
        ]
        for index, field, value in [
            (1, "schema_version", 2),
            (1, "case", "replace"),
            (1, "slot", 0),
            (1, "slot", "bad"),
            (1, "schema_version", True),
            (1, "user", "bad"),
            (1, "msec", 255),
            (2, "angles", [91, 92, 93]),
            (2, "buttons", 8),
            (2, "impulse", 0),
            (2, "zero_fields", 0),
            (3, "value", 0),
            (5, "event", "postthink"),
            (8, "globals_restored", False),
            (8, "slot", 2),
            (8, "user_before", 99),
        ]:
            events = copy.deepcopy(self.basic())
            events[index][field] = value
            examples.append(events)
        examples.append(self.basic() + [{"event": "failure"}])
        for events in examples:
            with self.subTest(events=events):
                self.assertEqual(
                    movement.analyze("basic", 0, self.transcript(events))["execution"],
                    "INCOMPLETE",
                )
        for data in (
            b"MOVE_EVENT nope\n",
            b'MOVE_EVENT {"event":NaN}\n',
            b"MOVE_EVENT []\n",
            b'MOVE_EVENT {"event":"failure","event":"ignored"}\n',
            b'MOVE_EVENT {"event":"unknown"}\n',
            b"x" * (movement.MAX_LOG + 1),
        ):
            with self.subTest(data=data[:100]):
                self.assertEqual(
                    movement.analyze("basic", 0, data)["execution"], "INCOMPLETE"
                )

    def test_crashes_and_nonzero_exits_never_confirm_input(self):
        for code, status in [(-11, "CRASHED"), (255, "ERROR")]:
            result = movement.analyze("basic", code, self.transcript(self.basic()))
            self.assertEqual(result["execution"], status)
            self.assertEqual(result["observation"], "NOT_ESTABLISHED")

    def test_replacement_requires_its_own_case_and_identity_evidence(self):
        events = self.basic()
        events[1]["case"] = "replace"
        events.insert(
            4, {"event": "replacement", "slot": 1, "old_user": 11, "new_user": 12}
        )
        events[-1]["user_now"] = 12
        result = movement.analyze("replace", 0, self.transcript(events))
        self.assertEqual(result["observation"], "REPLACEMENT_RECEIVED_OLD_INPUT")
        events.pop(4)
        self.assertEqual(
            movement.analyze("replace", 0, self.transcript(events))["execution"],
            "INCOMPLETE",
        )

    def test_queued_map_must_retire_after_return_and_reactivate(self):
        events = self.basic()
        events[1]["case"] = "queued-map"
        events += [
            {"event": "map_deactivate", "value": 1},
            {"event": "map_activate", "value": 2},
        ]
        self.assertEqual(
            movement.analyze("queued-map", 0, self.transcript(events))["observation"],
            "INPUT_AND_ORDER_CONFIRMED",
        )
        self.assertEqual(
            movement.analyze("queued-map", 0, self.transcript(events[:-1]))[
                "execution"
            ],
            "INCOMPLETE",
        )

    def test_hazard_cases_cannot_pass_on_a_basic_transcript(self):
        for case in ("replace", "nested-pre", "nested-pm", "sync-map"):
            events = self.basic()
            events[1]["case"] = case
            with self.subTest(case=case):
                self.assertEqual(
                    movement.analyze(case, 0, self.transcript(events))["execution"],
                    "INCOMPLETE",
                )

    def test_duration_splitting_and_first_slice_impulse(self):
        for case, requested, slices in (
            ("zero", 0, [0]),
            ("split", 101, [50, 50]),
            ("maximum", 255, [31] * 8),
        ):
            template = self.basic()
            events = copy.deepcopy(template[:2])
            events[1].update(case=case, msec=requested)
            for index, duration in enumerate(slices):
                callbacks = copy.deepcopy(template[2:8])
                callbacks[0].update(msec=duration, impulse=7 if index == 0 else 0)
                events += callbacks
            events.append(template[-1])
            with self.subTest(case=case):
                result = movement.analyze(case, 0, self.transcript(events))
                self.assertEqual(result["observation"], "INPUT_AND_ORDER_CONFIRMED")
                events[2]["msec"] += 1
                self.assertEqual(
                    movement.analyze(case, 0, self.transcript(events))["execution"],
                    "INCOMPLETE",
                )

    def nested_movement(self):
        events = self.basic()
        events[1]["case"] = "nested-pm"
        inner = [
            {"event": "nested_begin", "phase": "pm_move"},
            {
                "event": "cmd_start",
                "slot": 2,
                "msec": 10,
                "angles": [3, 4, 5],
                "forward": 17,
                "side": 19,
                "up": 23,
                "buttons": 2,
                "impulse": 3,
                "zero_fields": 1,
            },
            {"event": "command_reentry", "value": 1},
            {"event": "prethink", "slot": 2},
            {
                "event": "pm_move",
                "slot": 2,
                "angles": [3, 4, 5],
                "command_angles": [3, 4, 5],
            },
            {"event": "postthink", "slot": 2},
            {"event": "cmd_end", "slot": 2},
            {"event": "nested_return", "phase": "pm_move"},
            {"event": "movement_arena", "outer_slot": 1, "slot_now": 2},
        ]
        events[6:6] = inner
        events[-1].update(origin=[102, 202, 302], velocity=[17, 19, 23])
        return events

    def test_nested_interference_is_not_reported_as_input_confirmation(self):
        events = self.nested_movement()
        result = movement.analyze("nested-pm", 0, self.transcript(events))
        self.assertEqual(result["execution"], "COMPLETED")
        self.assertEqual(result["observation"], "NESTED_MOVEMENT_INTERFERENCE")
        for event in events:
            if event.get("slot") == 2:
                event["slot"] = 0
        self.assertEqual(
            movement.analyze("nested-pm", 0, self.transcript(events))["execution"],
            "INCOMPLETE",
        )

    def test_callbacks_and_reentry_must_be_inside_the_native_call(self):
        early_return = self.basic()
        early_return.insert(2, early_return.pop())
        late_begin = self.basic()
        late_begin.insert(-1, late_begin.pop(1))
        outside_mark = self.basic()
        outside_mark.append(outside_mark.pop(3))
        outside_nested = self.nested_movement()
        nested_markers = [
            event
            for event in outside_nested
            if event["event"] in ("nested_begin", "nested_return")
        ]
        outside_nested = [
            event for event in outside_nested if event not in nested_markers
        ] + nested_markers
        for case, events in (
            ("basic", early_return),
            ("basic", late_begin),
            ("basic", outside_mark),
            ("nested-pm", outside_nested),
        ):
            with self.subTest(events=events):
                self.assertEqual(
                    movement.analyze(case, 0, self.transcript(events))["execution"],
                    "INCOMPLETE",
                )

    def test_returned_map_identity_must_match_observed_lifecycle(self):
        events = self.basic()
        events[4:4] = [
            {"event": "map_deactivate", "value": 1},
            {"event": "map_activate", "value": 2},
        ]
        self.assertEqual(
            movement.analyze("basic", 0, self.transcript(events))["execution"],
            "INCOMPLETE",
        )
        events = self.basic()
        events[-1]["map_changed"] = True
        self.assertEqual(
            movement.analyze("basic", 0, self.transcript(events))["execution"],
            "INCOMPLETE",
        )

    def test_malformed_or_oversized_capture_does_not_hide_a_crash(self):
        for data in (b"MOVE_EVENT invalid\n", b"x" * (movement.MAX_LOG + 1)):
            result = movement.analyze("sync-map", -11, data)
            self.assertEqual(result["execution"], "CRASHED")
            self.assertEqual(result["observation"], "NOT_ESTABLISHED")
            self.assertTrue(result["errors"])

    def test_reentry_and_nested_markers_must_match_the_callback_phase(self):
        late_mark = self.basic()
        late_mark.insert(-1, late_mark.pop(3))
        premature_nested_return = self.nested_movement()
        returned = next(
            event
            for event in premature_nested_return
            if event["event"] == "nested_return"
        )
        premature_nested_return.remove(returned)
        index = next(
            i
            for i, event in enumerate(premature_nested_return)
            if event["event"] == "nested_begin"
        )
        premature_nested_return.insert(index + 1, returned)
        for case, events in (
            ("basic", late_mark),
            ("nested-pm", premature_nested_return),
        ):
            with self.subTest(events=events):
                self.assertEqual(
                    movement.analyze(case, 0, self.transcript(events))["execution"],
                    "INCOMPLETE",
                )

    def test_wait_stops_the_child_on_timeout_or_interruption(self):
        class Process:
            returncode = None
            stopped = False

            def __init__(self, failure):
                self.failure = failure

            def wait(self, timeout):
                if not self.stopped:
                    raise self.failure
                self.returncode = -15
                return self.returncode

            def poll(self):
                return self.returncode

            def terminate(self):
                self.stopped = True

        process = Process(subprocess.TimeoutExpired("fixture", 35))
        self.assertEqual(movement.wait_for_exit(process, 35), (-15, True))
        self.assertTrue(process.stopped)
        process = Process(KeyboardInterrupt())
        with self.assertRaises(KeyboardInterrupt):
            movement.wait_for_exit(process, 35)
        self.assertTrue(process.stopped)
        self.assertEqual(process.returncode, -15)
