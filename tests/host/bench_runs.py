"""Synthetic bench attempts in a temporary checkout. No driver or tool is executed."""
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from copy import deepcopy
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import runpy
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tests/acceptance"))
import bench
import accept
import prepare
import record
import replay
import runner
import swd

PROBE = "SYNTHETIC_DAP_1"


def elf(segments):
    # Enough ELF32 layout to exercise the real Flash-span reader. No executable code.
    raw = bytearray(52 + len(segments) * 32)
    raw[:6] = b"\x7fELF\x01\x01"
    struct.pack_into("<I", raw, 28, 52)
    struct.pack_into("<HH", raw, 42, 32, len(segments))
    for i, (base, size) in enumerate(segments):
        struct.pack_into("<5I", raw, 52 + 32 * i, 1, len(raw), 0, int(base, 16), size)
        raw.extend(bytes(size))
    return raw


def write(path, obj):
    data = json.dumps(obj).encode()
    path.write_bytes(data)
    return sha256(data).hexdigest()


class BenchRuns(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="ss-host-"))).resolve() / "套件 SDK"
        self.runs = self.root / "target/bench-runs"
        for module in (bench, accept, runner, record):
            stack.enter_context(patch.object(module, "ROOT", self.root))
        stack.enter_context(patch.object(bench, "RUNS", self.runs))
        stack.enter_context(patch.object(accept, "BENCH", self.root / "target/bench"))
        stack.enter_context(patch.object(subprocess, "run", side_effect=self.fake_runner))
        stack.enter_context(patch.object(swd, "invoke", side_effect=AssertionError("live access")))
        self.sleep = stack.enter_context(patch.object(accept.time, "sleep"))
        self.calls, self.failure_step = [], None
        self.out = stack.enter_context(redirect_stdout(io.StringIO()))
        stack.enter_context(redirect_stderr(io.StringIO()))
        self.fixture("D7", "f407ve-boot")

    def fixture(self, checkpoint, name, variant=None):
        board, case = name.split("-")
        # Reuse public example data only for record shape and arithmetic.
        row = replay.read(replay.CHECKPOINTS / (checkpoint + ".json"))["runs"][name]
        case = variant or case
        self.project = prepare.prepare(board, case, self.root / "target/boards")
        self.build = self.project / ".ss/build"
        self.build.mkdir(parents=True)
        self.program = dict(row["program"], probe=PROBE)
        raw = elf(self.program["segments"])
        (self.build / "firmware.elf").write_bytes(raw)
        self.digest = self.program["elf"] = sha256(raw).hexdigest()
        self.observation = dict(row["observation"], probe=PROBE, elf=self.digest)
        self.observation["test_metadata"] = dict(probe=PROBE, adapter_serial=PROBE, cwd=str(self.root),
                                                  other=[str(self.root), "captured " + PROBE])
        data = row["image"]
        image = dict(outcome="IMAGE_CONSISTENT", simulation=False, mode=self.program["mode"],
                     configuration_sha256=self.program["config"], elf_sha256=self.digest,
                     flash=dict(programmed_bytes=data["flash"]), ram=dict(loaded_or_reserved=data["ram"]),
                     cache=data["cache"], time_enforcement=data["timer"])
        self.image_hash = write(self.build / "image.json", image)
        src = row["source"]
        manifest = dict(schema=2, simulation=False, kernel=src["kernel"], command_digest=src["commands"],
                        toolchain=src["toolchain"], inputs={"project": {}},
                        files={"image.json": self.image_hash, "firmware.elf": self.digest})
        stamp = write(self.build / "evidence.json", manifest)
        (self.build / ".complete").write_text(stamp, encoding="ascii")
        self.argv = [board, case, "--probe", PROBE, "--confirm", self.program["board"]]
        if case not in accept.ACTIONS:
            self.argv += ["--seconds", str(self.observation["interval_s"])]
            if self.observation["halted_for_snapshots"]:
                self.argv.append("--halt-check")

    def fake_runner(self, cmd, *, cwd, env, stdout, stderr, stdin, timeout, check):
        self.assertEqual(cwd, self.root)
        self.assertEqual(env["SSRTOS_BENCH_ELF"], self.digest)
        self.assertTrue(Path(stdout.name).is_relative_to(self.runs))
        self.assertTrue(Path(stderr.name).is_relative_to(self.runs))
        self.assertTrue(check)
        if cmd[0] == sys.executable:
            self.assertEqual(cmd[1:3], ["-I", "tests/hardware/runner.py"])
            op = cmd[3]
        else:
            op = "snapshot" if "--snapshot" in cmd else cmd[1]
        self.calls.append(op)
        if op == "snapshot":
            self.assertTrue(Path(cmd[-1]).is_relative_to(self.runs))
            result = {"offline": True, "inspection": self.observation["inspection"]}
        else:
            self.assertIn("--execute", cmd)
            self.assertEqual(cmd[cmd.index("--probe") + 1], PROBE)
            self.assertEqual(cmd[cmd.index("--confirm") + 1], self.program["board"])
            result = self.program if op == "flash" else self.observation
            if op == "inspect":
                result = dict(ok=True, data=result)
        stderr.write((PROBE + " " + str(self.root)).encode())
        if self.failure_step == op:
            raise subprocess.CalledProcessError(7, cmd)
        stdout.write(json.dumps(result).encode())
        return subprocess.CompletedProcess(cmd, 0)

    def launch(self, identifier, *extra, live=True):
        bench.main([*self.argv, "--run-id", identifier, *extra, *(["--execute"] if live else [])])

    def public(self, identifier):
        result = (self.runs / identifier / "public.json").read_text(encoding="utf8")
        for private in (PROBE, self.root.name, '"/', "\\\\", '"probe"'):
            self.assertNotIn(private, result)
        return json.loads(result)

    def test_default_and_ambiguous_requests(self):
        self.launch("plan", live=False)
        self.assertIn("PLAN", self.out.getvalue())
        bench.main(["g474rc", "quota", "--probe", PROBE, "--run-id", "plan"])
        self.assertIn("UNKNOWN", self.out.getvalue())
        for name in ("../escape", "x/y", "x\\y", "C:bad", ".hidden", "con", "aux", "a" * 49, PROBE.lower()):
            with self.assertRaises(ValueError):
                self.launch(name)
        for argv in (["--exec"], ["--execute"], ["--execute", "--confirm", "STM32G474RCT6@SWD-HSI"],
                     ["--probe", "other"], ["--run-id", "other"], ["--seconds", "nan"],
                     ["--expect-elf", "not-a-hash"], ["--expect-elf", "1"*64],
                     ["--seconds", "1000"], ["--observe-only", "../x"]):
            with self.assertRaises((SystemExit, ValueError)):
                bench.main(["f407ve", "boot", "--probe", PROBE, "--run-id", "test", *argv])
        for argv in (["f407ve", "boot", "--run-id", "test"], ["f407ve", "boot", "--probe", PROBE]):
            with self.assertRaises(SystemExit):
                bench.main(argv)
        self.assertFalse(self.runs.exists())
        self.assertEqual(self.calls, [])

    def test_probe_lock_and_read_only_barrier(self):
        self.runs.mkdir(parents=True)
        with bench.exclusive(PROBE):
            with self.assertRaises(OSError):
                with bench.exclusive(PROBE.lower()):
                    raise AssertionError("concurrent probe use")
            with bench.exclusive("OTHER_DAP"):
                pass
        with bench.exclusive(PROBE):
            pass
        args = bench.options([*self.argv, "--run-id", "test", "--execute"])
        args.observe_only = "prior"
        with self.assertRaisesRegex(ValueError, "retry cannot program"):
            accept.step(args, args.case, self.project, self.digest, "flash", self.fake_runner)
        self.assertEqual(self.calls, [])

    def test_success_and_immutable_archive(self):
        self.launch("first", "--expect-elf", self.digest)
        report = self.public("first")
        self.assertEqual(report["status"], "PASS")
        replay.verify("current", "f407ve-boot", report)
        with self.assertRaises(ValueError):
            self.launch("first")
        self.assertEqual(self.calls, ["flash", "observe"])
        self.assertIn(PROBE, (self.runs / "first/raw/flash.stderr").read_text(encoding="utf8"))
        self.assertEqual(self.public("first"), report)
        self.assertFalse((self.root / "tests").exists())

    def test_retry_and_failed_observation(self):
        self.failure_step = "observe"
        with self.assertRaisesRegex(ValueError, "UNKNOWN"):
            self.launch("first")
        earlier = self.public("first")
        self.assertEqual((earlier["stage"], earlier["status"]), ("observe", "UNKNOWN"))
        self.failure_step = None
        self.launch("plan", "--observe-only", "first", live=False)
        self.launch("again", "--observe-only", "first")
        self.assertEqual(self.calls, ["flash", "observe", "observe"])
        self.assertEqual(self.public("again")["status"], "PASS")
        self.assertEqual(self.public("first"), earlier)
        self.assertFalse((self.runs / "again/raw/flash.stdout").exists())
        self.assertFalse((self.runs / "plan").exists())

    def test_bad_program_or_changed_prior(self):
        self.failure_step = "flash"
        with self.assertRaisesRegex(ValueError, "UNKNOWN"):
            self.launch("failed")
        with self.assertRaises((ValueError, OSError)):
            self.launch("wrong", "--observe-only", "failed")
        self.assertEqual(self.calls, ["flash"])
        self.failure_step = None
        self.launch("complete")
        self.calls.clear()
        path = self.runs / "complete/raw/receipt.json"
        receipt = replay.read(path)
        for field, value in (("probe", "ANOTHER"), ("verified", False), ("elf", "1"*64),
                             ("config", "2"*64), ("write_protection", True), ("artifact", "UNKNOWN"),
                             ("segments", [["0x8000000", 1]]), ("model", "other"), ("cpuid", "00000000")):
            changed = deepcopy(receipt)
            changed["program"][field] = value
            write(path, changed)
            write(path.parent / "flash.stdout", changed["program"])
            with self.assertRaises(ValueError):
                self.launch("retry", "--observe-only", "complete")
        write(path, receipt)
        write(path.parent / "flash.stdout", receipt["program"])
        self.argv[self.argv.index(PROBE)] = "OTHER"
        with self.assertRaises(ValueError):
            self.launch("wrongprobe", "--observe-only", "complete")
        self.assertFalse((self.runs / "retry").exists())
        self.assertEqual(self.calls, [])

    def test_wrong_result_stays_failed(self):
        original = self.observation
        for index, changed in enumerate((dict(elf="5"*64), dict(probe="wrong"), dict(matched_elf=False),
                                         dict(result="FAIL"), dict(cfsr=1), dict(interval_s=0),
                                         dict(idcode="12345678"), dict(delta={"ticks": 1, "rounds": 1}))):
            self.observation = dict(original, **changed)
            key = "bad" + str(index)
            with self.assertRaisesRegex(ValueError, "FAIL"):
                self.launch(key)
            self.assertEqual(self.public(key)["status"], "FAIL")
        self.assertEqual(self.calls, ["flash", "observe"] * 8)

    def test_legacy_batch_stops_before_any_program(self):
        archived = record.destination("f407ve-services", "observe")
        archived.parent.mkdir(parents=True)
        archived.write_bytes(b"historical")
        argv = ["accept.py", "f407ve", "boot", "services", "--probe", PROBE,
                "--execute", "--confirm", self.program["board"]]
        with patch.object(sys, "argv", argv), patch.object(accept, "offline", side_effect=AssertionError()):
            with self.assertRaisesRegex(ValueError, "bench.py"):
                accept.main()
        with self.assertRaisesRegex(ValueError, "bench.py"):
            record.record("f407ve-services")
        self.assertEqual(archived.read_bytes(), b"historical")
        capture = self.root / "target/bench/artifacts/f407ve-boot" / self.digest[:16]
        capture.mkdir(parents=True)
        (capture / "firmware.elf").write_bytes(b"previous")
        with self.assertRaisesRegex(ValueError, "legacy capture"):
            record.check_capture(self.project, self.digest)
        self.assertEqual(self.calls, [])

    def test_runner_pin_and_offline_image_changes(self):
        with patch.dict(os.environ, {}, clear=True):
            runner.check_planned_elf(self.digest)
            os.environ["SSRTOS_BENCH_ELF"] = self.digest
            runner.check_planned_elf(self.digest)
            for wrong in ("", "0"*64, "target/other.elf"):
                os.environ["SSRTOS_BENCH_ELF"] = wrong
                with self.assertRaisesRegex(SystemExit, "SS720"):
                    runner.check_planned_elf(self.digest)
        with patch.object(Path, "resolve", return_value=self.root):
            with self.assertRaisesRegex(ValueError, "redirected"):
                bench.location("attempt")
        original = (self.build / ".complete").read_bytes()
        (self.build / ".complete").write_bytes(b"x")
        with self.assertRaises(ValueError):
            self.launch("badmanifest")
        (self.build / ".complete").write_bytes(original)
        (self.build / "firmware.elf").write_bytes(b"changed")
        with self.assertRaises(ValueError):
            self.launch("changed")
        self.assertEqual(self.calls, [])

    def test_runner_checks_plan_before_swd(self):
        hw, _ = replay.plan("f407ve", "boot")
        write(self.build / "resolved.json", {"hardware": hw})
        result = dict(simulation=False, mode="Standard", status="STANDARD",
                      verification=dict(scope="artifact", status="PASS"),
                      image_sha256=self.image_hash, elf_sha256=self.digest)
        write(self.build / "report.json", result)
        args = ["runner.py", "flash", str(self.project), "--execute", "--adapter", "cmsis-dap",
                "--probe", PROBE, "--confirm", self.program["board"]]
        response = subprocess.CompletedProcess(["fake"], 0, json.dumps(dict(data=result)).encode())
        with patch.dict(os.environ, SSRTOS_CLI="fake", SSRTOS_BENCH_ELF="1"*64), \
                patch.object(sys, "argv", args), patch.object(subprocess, "run", return_value=response) as verify, \
                patch.object(swd, "confirm_core", side_effect=AssertionError("unexpected SWD")):
            with self.assertRaisesRegex(SystemExit, "SS720 firmware no longer matches"):
                runner.main()
            self.assertEqual(verify.call_args.args[0][1], "verify")

    @unittest.skipUnless("io_trace" in prepare.GUARD, "requires the SSBT1 interval fixtures")
    def test_ssbt1_attempts(self):
        # Compose historical observation shapes with synthetic 512-row traces.
        tools = runpy.run_path(str(ROOT / "tests/host/interval_trace.py"))
        for board in accept.BOARDS:
            for stage, original, case in (("D6", "lock_recovery", "lock_trace"),
                                          ("D8", "stepped", "io_trace"), ("D8", "adc_window", "adc_trace")):
                with self.subTest(board=board, case=case):
                    self.fixture(stage, board + "-" + original, case)
                    name, model = "bench_" + case, self.program["model"]
                    fault_tick = self.observation["events"][0]["tick"] if case == "lock_trace" else None
                    header, rows = tools["synthetic"](name, model, fault_tick=fault_tick)
                    raw = struct.pack("<24I", *header) + b"".join(struct.pack("<8I", *r) for r in rows)
                    summary = tools["it"].analyze(header, rows, name, model)
                    self.observation.update(test=name, trace=dict(header=header, rows=rows, summary=summary,
                                                                 sha256=sha256(raw).hexdigest()))
                    self.calls.clear()
                    self.sleep.reset_mock()
                    self.launch(board + "-" + case)
                    self.sleep.assert_called_once_with(12.0)
                    self.assertEqual(self.calls, ["flash", "observe"])
                    self.assertEqual(self.public(board + "-" + case)["status"], "PASS")

    def test_ssbt1_unrelated_fault_tick_rejected(self):
        tools = runpy.run_path(str(ROOT / "tests/host/interval_trace.py"))
        self.fixture("D6", "f407ve-lock_recovery", "lock_trace")
        name, model = "bench_lock_trace", self.program["model"]
        fault = self.observation["events"][0]["tick"]
        header, rows = tools["synthetic"](name, model, fault_tick=fault + 1)
        raw = struct.pack("<24I", *header) + b"".join(struct.pack("<8I", *r) for r in rows)
        summary = tools["it"].analyze(header, rows, name, model)
        self.observation.update(test=name, trace=dict(header=header, rows=rows, summary=summary,
                                                     sha256=sha256(raw).hexdigest()))
        with self.assertRaisesRegex(ValueError, "FAIL at replay"):
            self.launch("different-tick")
        self.assertEqual(self.public("different-tick")["status"], "FAIL")

    def test_protected_cycles_inspection_and_settle(self):
        for label, name, actions in (("D6", "h743zi-lock_recovery", ["flash", "observe"]),
                                     ("D9", "g474rc-service_load", ["flash", "cycles"]),
                                     ("D9", "f407ve-observer", ["flash", "inspect", "snapshot"])):
            self.fixture(label, name)
            self.calls.clear()
            self.launch(name)
            self.assertEqual(self.calls, actions)
            self.assertEqual(self.public(name)["status"], "PASS")
        for case, delay in (("quota", 6.0), ("lock_trace", 12.0), ("io_trace", 12.0), ("adc_trace", 12.0)):
            self.sleep.reset_mock()
            accept.settle(case)
            self.sleep.assert_called_once_with(delay)


if __name__ == "__main__":
    unittest.main()
