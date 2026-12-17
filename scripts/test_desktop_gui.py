#!/usr/bin/env python3
"""GTK-independent tests for bounded reports and owned-process cancellation."""
import base64
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools/desktop-gui"))
from entropy_gui.model import MAX_RECORD_BYTES, ReportError, StreamModel, configuration, decode_record, safe_text
from entropy_gui.process import ClientSession, MAX_STDERR_BYTES, _PipeReader, describe, spawn_owned, stop_owned, _signal
from entropy_gui.server_process import ServerSession


def start_record():
    return {"schema_version": 1, "type": "run_start", "settings": {
        "endpoint": "https://user:password@example.org/data?token=secret#fragment",
        "mode": "pull", "shannon_threshold_bits_per_byte": 7.999}}


def sample_record(prefix=b"\x00\xff"):
    return {"schema_version": 1, "type": "sample", "elapsed_ms": 1000.0,
            "received_bytes": 1048576, "sample_bytes": max(256, len(prefix)),
            "shannon_bits_per_byte": 7.999123, "shannon_assessment": "OK",
            "waterfall_prefix_base64": base64.b64encode(prefix).decode()}


def summary_record():
    return {"schema_version": 1, "type": "run_summary", "elapsed_ms": 1000.0,
            "received_bytes": 1048576, "received_mib_per_second": 1.0,
            "last_shannon_assessment": "OK", "failed": False}


def encode(value):
    return json.dumps(value).encode() + b"\n"


def wait_until(check, timeout=4):
    deadline = time.monotonic() + timeout
    while not check():
        if time.monotonic() > deadline:
            raise AssertionError("Child process did not reach the expected state")
        time.sleep(.01)


class ModelTests(unittest.TestCase):
    def test_history_and_snapshots_are_bounded_and_independent(self):
        model = StreamModel(history_limit=2)
        model.feed_line(encode(start_record()))
        for value in range(10):
            model.feed_line(encode(sample_record(bytes([value]) * 256)))
        state = model.snapshot()
        self.assertEqual(state["rows"], (b"\x09" * 256, b"\x08" * 256))
        self.assertEqual(state["settings"]["endpoint"], "https://example.org/data")
        self.assertNotIn("waterfall_prefix_base64", state["sample"])
        state["sample"]["received_bytes"] = 0
        self.assertEqual(model.snapshot()["sample"]["received_bytes"], 1048576)
        revision = model.snapshot()["revision"]
        model.reset()
        self.assertEqual(model.snapshot()["rows"], ())
        self.assertGreater(model.snapshot()["revision"], revision)

    def test_ordinary_reports_without_raw_prefix_still_work(self):
        model = StreamModel()
        value = sample_record()
        del value["waterfall_prefix_base64"]
        model.feed_line(encode(value))
        model.feed_line(encode(summary_record()))
        self.assertFalse(model.snapshot()["rows"])
        self.assertEqual(model.snapshot()["sample"]["shannon_bits_per_byte"], 7.999123)
        self.assertEqual(model.snapshot()["summary"]["received_mib_per_second"], 1)

    def test_actual_client_lifecycle_includes_measurement_start(self):
        model = StreamModel()
        for value in (start_record(), {"schema_version": 1, "type": "measurement_start"},
                      sample_record(), summary_record()):
            model.feed_line(encode(value))
        self.assertEqual(model.snapshot()["rows"], (b"\x00\xff",))
        self.assertFalse(model.snapshot()["summary"]["failed"])

    def test_prefix_must_be_valid_bounded_and_within_sample(self):
        for prefix in ("?", "A" * 345, base64.b64encode(bytes(257)).decode()):
            with self.subTest(prefix=prefix[:12]), self.assertRaises(ReportError):
                StreamModel().feed_line(encode({**sample_record(), "waterfall_prefix_base64": prefix}))
        with self.assertRaises(ReportError):
            StreamModel().feed_line(encode({**sample_record(), "sample_bytes": 1}))

    def test_rejects_nonfinite_corrupt_unsupported_and_oversized_reports(self):
        for data in (b'{"schema_version":1,"type":"sample","x":NaN}',
                     b'{"schema_version":1,"schema_version":2}',
                     b'{"schema_version":true}', b'[]', b'{', b'\xff',
                     b' ' * (MAX_RECORD_BYTES + 1)):
            with self.subTest(data=data[:50]), self.assertRaises(ReportError):
                decode_record(data)
        with self.assertRaises(ReportError):
            StreamModel().feed_line(b" " * (MAX_RECORD_BYTES + 1))
        for changed in ({"shannon_bits_per_byte": float("inf")}, {"shannon_bits_per_byte": 8.01},
                        {"received_bytes": -1}, {"received_bytes": True},
                        {"elapsed_ms": 10 ** 400}, {"shannon_assessment": "UNVERIFIED"}, {"type": "future"}):
            with self.subTest(changed=changed), self.assertRaises(ReportError):
                StreamModel().feed_line(encode({**sample_record(), **changed}))

    def test_configuration_is_explicitly_not_runtime_health(self):
        value = {"schema_version": 1, "type": "configuration", "role": "server", "live": False,
                 "settings": {"drbg": "chacha20"}, "features": {"https": True}}
        self.assertFalse(configuration(encode(value), "server")["live"])
        self.assertEqual(configuration(encode(value), "server")["backends"], {})
        inventory = {"drbg": {"chacha20": True, "rdrand-experimental": False}}
        self.assertEqual(configuration(encode({**value, "backends": inventory}), "server")["backends"], inventory)
        for bad in ([], {"drbg": None}, {"drbg": {"bad\nname": True}}, {"drbg": {"rdrand-experimental": 1}}):
            with self.subTest(backends=bad), self.assertRaises(ReportError):
                configuration(encode({**value, "backends": bad}), "server")
        for changed in ({"live": True}, {"role": "client"}, {"features": {"https": "yes"}}):
            with self.subTest(changed=changed), self.assertRaises(ReportError):
                configuration(encode({**value, **changed}), "server")

    def test_controls_and_credentials_are_not_displayed(self):
        text = safe_text("\x1b[31merror\x1b[0m\x00 https://user:password@example.org/path?token=secret#fragment\n")
        self.assertEqual(text, "error https://example.org/path\n")
        for scheme in ("HTTPS", "HtTp", "WSS", "Ws"):
            text = safe_text(f"failure {scheme}://operator:password@example.org/path?token=secret#fragment")
            self.assertEqual(text, f"failure {scheme.lower()}://example.org/path")
        for limit in (0, 129, True):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                StreamModel(history_limit=limit)


class ExecutableDiagnosticsTests(unittest.TestCase):
    def test_windows_path_is_displayed_literally_without_repr_escaping(self):
        for role in ("server", "client"):
            with self.subTest(role=role):
                binary = fr"C:\Users\Test User\Downloads\entropy-{role}.exe"
                with mock.patch("entropy_gui.process.spawn_owned",
                                side_effect=FileNotFoundError(2, "The system cannot find the file specified")) as spawn:
                    with self.assertRaises(RuntimeError) as caught:
                        describe(binary, [], role)
                message = str(caught.exception)
                self.assertIn(f'executable "{binary}"', message)
                self.assertNotIn(f"executable {binary!r}", message)
                spawn.assert_called_once_with([binary, "-describe-json=true"])

    def test_missing_inspection_executable_names_selected_file_and_path_option(self):
        with tempfile.TemporaryDirectory(prefix="entropy gui missing ") as directory:
            for role in ("server", "client"):
                with self.subTest(role=role):
                    binary = Path(directory) / ("entropy-" + role + ".exe")
                    with self.assertRaises(RuntimeError) as caught:
                        describe(binary, [], role)
                    self.assertIsInstance(caught.exception.__cause__, FileNotFoundError)
                    message = str(caught.exception)
                    self.assertIn(str(binary), message)
                    self.assertIn("--" + role + "-binary PATH before --", message)
                    self.assertIn("No configuration file is required", message)

    def test_failed_client_launch_keeps_previous_sample_and_can_be_retried(self):
        with tempfile.TemporaryDirectory(prefix="entropy gui missing ") as directory:
            binary = Path(directory) / "entropy-client.exe"
            model = StreamModel()
            model.feed_line(encode(sample_record()))
            before = model.snapshot()
            session = ClientSession(binary, [], model)
            self.addCleanup(session.stop)
            for _ in range(2):
                with self.assertRaises(RuntimeError) as caught:
                    session.start()
                self.assertIn(str(binary), str(caught.exception))
                self.assertIn("--client-binary PATH before --", str(caught.exception))
                self.assertIsInstance(caught.exception.__cause__, FileNotFoundError)
                self.assertFalse(session.snapshot()["running"])
                self.assertEqual(model.snapshot(), before)


@unittest.skipUnless(sys.platform.startswith("linux"), "POSIX executable-script fixtures require Linux")
class ProcessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="entropy-gui-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def binary(self, body):
        path = self.root / ("cli-" + str(len(list(self.root.glob("cli-*")))))
        path.write_text("#!" + sys.executable + "\n" + body)
        path.chmod(0o700)
        return path

    def test_describe_is_dry_run_and_never_uses_a_shell(self):
        marker = self.root / "shell-side-effect"
        literal = "$(touch " + str(marker) + ")"
        binary = self.binary("import sys,json\nassert sys.argv[1]=='-describe-json=true'\n"
                             "print(json.dumps({'schema_version':1,'type':'configuration','role':'server','live':False,"
                             "'settings':{'argument':sys.argv[2]},'features':{'https':True}}))\n")
        value = describe(binary, [literal], "server")
        self.assertEqual(value["settings"]["argument"], literal)
        self.assertFalse(marker.exists())

    def test_explicit_executable_with_spaces_is_inspected(self):
        binary = self.binary("import sys,json\nassert sys.argv[1]=='-describe-json=true'\n"
                             "print(json.dumps({'schema_version':1,'type':'configuration','role':'server','live':False,"
                             "'settings':{'argument':sys.argv[2]},'features':{}}))\n")
        binary = binary.rename(self.root / "server with spaces")
        self.assertEqual(describe(binary, ["value with spaces"], "server")["settings"]["argument"],
                         "value with spaces")

    def test_missing_explicit_path_never_substitutes_a_different_path_executable(self):
        marker = self.root / "wrong-version-ran"
        alternative = self.binary("from pathlib import Path\nPath(" + repr(str(marker)) + ").touch()\n"
                                  "import json\nprint(json.dumps({'schema_version':1,'type':'configuration',"
                                  "'role':'server','live':False,'settings':{},'features':{}}))\n")
        selected = self.root / "different directory" / alternative.name
        with mock.patch.dict(os.environ, {"PATH": str(self.root)}):
            with self.assertRaises(RuntimeError) as caught:
                describe(selected, [], "server")
        self.assertIn(str(selected), str(caught.exception))
        self.assertFalse(marker.exists())

    def test_old_describe_flag_is_distinguished_from_other_invalid_flags(self):
        for flag, old in (("describe-json", True), ("describe-json-extra", False), ("bad-option", False)):
            with self.subTest(flag=flag):
                detail = "flag provided but not defined: -" + flag + "\n"
                binary = self.binary("import sys\nsys.stderr.write(" + repr(detail) + ")\nsys.exit(2)\n")
                with self.assertRaises(RuntimeError) as caught:
                    describe(binary, [], "server")
                message = str(caught.exception)
                self.assertIn(str(binary), message)
                if old:
                    self.assertIn("does not support -describe-json", message)
                    self.assertIn("v2.2.0 or newer", message)
                    self.assertIn("--server-binary PATH before --", message)
                else:
                    self.assertIn(detail.strip(), message)
                    self.assertNotIn("does not support -describe-json", message)

    def test_rejects_dry_run_overrides_and_hidden_output_before_spawn(self):
        marker = self.root / "ran"
        binary = self.binary("from pathlib import Path\nPath(" + repr(str(marker)) + ").touch()\n")
        for option in ("-describe-json=false", "--describe-json=false", "--", "-h", "--help"):
            with self.subTest(option=option), self.assertRaises(ValueError):
                describe(binary, [option], "server")
        for option in ("-output=bytes.bin", "--output-device=/dev/urandom", "-writeout=false",
                       "-report=stats.jsonl", "-headless=false", "-debug", "-output-bytes=1"):
            with self.subTest(option=option), self.assertRaises(ValueError):
                ClientSession(binary, [option])
        self.assertFalse(marker.exists())

    def test_inspection_timeout_and_output_bound_reap_owned_child(self):
        pid_path = self.root / "pid"
        binary = self.binary("import os,time\nfrom pathlib import Path\nPath(" + repr(str(pid_path)) + ").write_text(str(os.getpid()))\ntime.sleep(30)\n")
        began = time.monotonic()
        with self.assertRaisesRegex(RuntimeError, "timed out"):
            describe(binary, [], "server")
        self.assertLess(time.monotonic() - began, 4)
        with self.assertRaises(ProcessLookupError):
            os.kill(int(pid_path.read_text()), 0)
        binary = self.binary("import os,time\nos.write(1,b'x'*70000)\ntime.sleep(30)\n")
        with self.assertRaisesRegex(RuntimeError, "64 KiB"):
            describe(binary, [], "server")

    def test_session_drains_both_pipes_and_only_keeps_bounded_state(self):
        records = [start_record()] + [sample_record(bytes([index])) for index in range(200)] + [summary_record()]
        data = b"".join(map(encode, records))
        binary = self.binary("import os,sys\nassert sys.argv[-3:]==['-headless=true','-report=-','-report-waterfall=true']\n"
                             "os.write(2,b'e'*1000000)\nos.write(1," + repr(data) + ")\n")
        session = ClientSession(binary, [], StreamModel(history_limit=3))
        self.addCleanup(session.stop)
        session.start()
        wait_until(lambda: bool(session.snapshot()["summary"]))
        session.stop()
        state = session.snapshot()
        self.assertEqual(state["returncode"], 0)
        self.assertFalse(state["error"])
        self.assertLessEqual(len(state["stderr"]), MAX_STDERR_BYTES)
        self.assertEqual(state["rows"], (bytes([199]), bytes([198]), bytes([197])))

    def test_gui_metrics_polling_adds_final_cli_disable_override(self):
        data = encode(start_record()) + encode(summary_record())
        binary = self.binary(
            "import os,sys\n"
            "assert '-metrics-url=https://127.0.0.1:6061/metrics' in sys.argv\n"
            "assert '-metrics-ca-file=private metrics CA.pem' in sys.argv\n"
            "assert sys.argv[-2:]==['-metrics-url=','-metrics-ca-file=']\n"
            "os.write(1," + repr(data) + ")\n"
        )
        session = ClientSession(
            binary,
            ["-metrics-url=https://127.0.0.1:6061/metrics", "-metrics-ca-file=private metrics CA.pem"],
            report_performance=True,
            suppress_metrics_polling=True,
        )
        self.addCleanup(session.stop)
        session.start()
        wait_until(lambda: bool(session.snapshot()["summary"]))
        wait_until(lambda: not session.snapshot()["running"])
        self.assertEqual(session.snapshot()["returncode"], 0)
        self.assertFalse(session.snapshot()["error"])

    def test_truncated_or_invalid_reports_stop_acquisition(self):
        for data, message in ((b'{"schema_version":1', "Truncated"), (b'bad json\n', "Invalid JSON"),
                              (b'x' * (MAX_RECORD_BYTES + 1), "64 KiB")):
            binary = self.binary("import os\nos.write(1," + repr(data) + ")\n")
            session = ClientSession(binary, [])
            self.addCleanup(session.stop)
            session.start()
            wait_until(lambda: bool(session.snapshot()["error"]))
            session.stop()
            self.assertIn(message, session.snapshot()["error"])
            self.assertFalse(session.snapshot()["running"])

    def test_cancel_stubborn_busy_child_does_not_touch_other_process(self):
        ready = self.root / "ready"
        binary = self.binary("import os,signal\nfrom pathlib import Path\nsignal.signal(signal.SIGTERM,signal.SIG_IGN)\n"
                             "Path(" + repr(str(ready)) + ").touch()\ndata=" + repr(encode(sample_record())) + "\n"
                             "while True:\n os.write(1,data*100)\n os.write(2,b'busy'*1000)\n")
        unrelated = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(30)"])
        self.addCleanup(lambda: (unrelated.terminate(), unrelated.wait(timeout=2)))
        session = ClientSession(binary, [])
        self.addCleanup(session.stop)
        session.start()
        wait_until(ready.exists)
        began = time.monotonic()
        session.stop()
        self.assertLess(time.monotonic() - began, 2.1)
        self.assertFalse(session.snapshot()["running"])
        self.assertTrue(session.snapshot()["forced_stop"])
        self.assertIn("forced termination", session.snapshot()["error"])
        self.assertFalse(session._thread.is_alive())
        self.assertIsNone(unrelated.poll())
        self.assertLessEqual(len(session.snapshot()["rows"]), 128)

    def test_inherited_busy_pipe_does_not_keep_pump_alive_after_client_exit(self):
        leaf = "import os\ndata=" + repr(encode(sample_record())) + "\nwhile True:\n os.write(1,data*100)\n"
        binary = self.binary("import subprocess,sys\nsubprocess.Popen([sys.executable,'-c'," + repr(leaf) + "],stderr=subprocess.DEVNULL)\n")
        session = ClientSession(binary, [])
        self.addCleanup(session.stop)
        session.start()
        wait_until(lambda: session.snapshot()["returncode"] is not None)
        wait_until(lambda: not session._thread.is_alive(), timeout=1)
        self.assertFalse(session.snapshot()["running"])

    def test_restart_resets_model_only_after_previous_pump_has_finished(self):
        body = ("import json,os,time\nrecord=" + repr(sample_record()) + "\n"
                "record['received_bytes']=os.getpid()\n"
                "while True:\n print(json.dumps(record),flush=True);time.sleep(.01)\n")
        session = ClientSession(self.binary(body), [])
        self.addCleanup(session.stop)
        session.start()
        first = session._child.pid
        wait_until(lambda: session.snapshot()["sample"].get("received_bytes") == first)
        with self.assertRaisesRegex(RuntimeError, "still stopping"):
            session.start()
        session.stop()
        self.assertFalse(session._thread.is_alive())
        self.assertFalse(session.snapshot()["running"])
        session.start()
        second = session._child.pid
        self.assertNotEqual(first, second)
        wait_until(lambda: session.snapshot()["sample"].get("received_bytes") == second)
        self.assertFalse(session.snapshot()["forced_stop"])
        self.assertFalse(session.snapshot()["error"])

    def test_reaped_child_with_delayed_pipe_pump_gets_bounded_close_fallback(self):
        session = ClientSession("owned-fixture", [])
        child = mock.Mock()
        child.poll.return_value = 1
        thread = mock.Mock()
        thread.is_alive.side_effect = [True, False, False]
        session._child = child
        session._thread = thread

        with mock.patch("entropy_gui.process.stop_owned", return_value=True):
            session.stop()

        self.assertEqual(thread.join.call_args_list, [mock.call(timeout=.5), mock.call(timeout=.5)])
        child.stdout.close.assert_called_once_with()
        child.stderr.close.assert_called_once_with()
        state = session.snapshot()
        self.assertFalse(state["running"])
        self.assertTrue(state["forced_stop"])
        self.assertIn("forced termination", state["error"])
        self.assertNotIn("pipe cleanup did not complete", state["error"])

    def test_reaped_stop_does_not_report_its_deliberate_pipe_close_as_failure(self):
        session = ClientSession("owned-fixture", [])
        child = mock.Mock()
        child.poll.return_value = 0
        child.wait.return_value = 0
        reader = mock.MagicMock()
        reader.__enter__.return_value = reader
        reader.pipes = [child.stdout]
        reader.read.side_effect = OSError("closed by stop")
        session._stopping = True

        with mock.patch("entropy_gui.process._PipeReader", return_value=reader), \
                mock.patch("entropy_gui.process.stop_owned", return_value=False):
            session._pump(child)

        self.assertFalse(session.snapshot()["error"])


class SpawnTests(unittest.TestCase):
    @contextmanager
    def child_exiting_after_empty_read(self, body):
        # Hold both output pipes open and empty until a real read returns.
        # Then make the child write and exit before the pump resumes.
        command = [sys.executable, "-c", "import os, sys\nsys.stdin.buffer.read(1)\n" + body]
        read = _PipeReader.read
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, bufsize=0) as child:
            def read_then_exit(reader, timeout=.05):
                if child.stdin.closed:
                    return read(reader, timeout)
                ready = read(reader, timeout=0)
                self.assertEqual(ready, [])
                child.stdin.close()
                child.wait(timeout=4)
                return ready

            with mock.patch.object(_PipeReader, "read", read_then_exit):
                yield child

    def test_inspection_preserves_last_validation_error(self):
        body = "os.write(2, b'shannon-threshold must be between 0 and 8\\n')\nsys.exit(2)"
        with self.child_exiting_after_empty_read(body) as child, \
                mock.patch("entropy_gui.process._spawn_utility", return_value=child):
            with self.assertRaisesRegex(RuntimeError, "shannon-threshold must be between 0 and 8"):
                describe("entropy-client", ["-shannon-threshold=9"], "client")

    def test_owned_sessions_preserve_final_output_after_empty_read(self):
        for session_type, module in ((ClientSession, "process"), (ServerSession, "server_process")):
            with self.subTest(session=session_type.__name__):
                session = session_type("owned-fixture", [])
                report = encode(summary_record())
                body = f"os.write(1, {report!r})\nos.write(2, b'final diagnostic\\n')"
                with self.child_exiting_after_empty_read(body) as child, \
                        mock.patch(f"entropy_gui.{module}._spawn_utility", return_value=child):
                    session.start()
                    try:
                        wait_until(lambda: not session.snapshot()["running"])
                    finally:
                        session.stop()
                state = session.snapshot()
                self.assertIn("final diagnostic", state["stderr"])
                if session_type is ClientSession:
                    self.assertEqual(state["summary"]["received_bytes"], 1048576)

    def test_explicit_file_outputs_are_supported_for_server_fixtures(self):
        with tempfile.TemporaryFile() as output:
            child = spawn_owned([sys.executable, "-c", "print('fixture output')"], stdout=output, stderr=output)
            self.assertEqual(child.wait(timeout=4), 0)
            output.seek(0)
            self.assertIn(b"fixture output", output.read())

    def test_windows_command_scripts_are_rejected_before_spawn(self):
        with mock.patch("entropy_gui.process.sys.platform", "win32"):
            for binary in ("helper.cmd", "helper.BAT", "helper.cmd ", "helper.BAT."):
                with self.subTest(binary=binary), self.assertRaisesRegex(ValueError, "native executable"):
                    spawn_owned([binary, "&echo unwanted"])

    def test_windows_natural_exit_racing_console_signal_is_not_forced(self):
        child = mock.Mock(pid=42)
        child.poll.return_value = 0
        kernel = mock.Mock()
        kernel.GenerateConsoleCtrlEvent.return_value = False
        with mock.patch("entropy_gui.process.sys.platform", "win32"), \
                mock.patch("entropy_gui.process._windows_api", return_value=kernel):
            self.assertTrue(_signal(child))
        kernel.GenerateConsoleCtrlEvent.assert_called_once_with(1, 42)
        child.terminate.assert_not_called()
        child.poll.return_value = None
        child.wait.return_value = 0
        with mock.patch("entropy_gui.process._signal", return_value=False):
            self.assertFalse(stop_owned(child))
        child.wait.side_effect = [subprocess.TimeoutExpired("owned-cli", 1.5), 0]
        with mock.patch("entropy_gui.process._signal", return_value=True):
            self.assertFalse(stop_owned(child))


@unittest.skipUnless(sys.platform == "win32", "Native Windows pipe and console adapter required")
class WindowsProcessTests(unittest.TestCase):
    def python_session(self, body, model=None):
        # Keep test data out of CreateProcess's 32767-character command line.
        # A Python file also avoids Windows command-script interpretation.
        directory = tempfile.TemporaryDirectory(prefix="entropy-gui-windows-")
        self.addCleanup(directory.cleanup)
        script = Path(directory.name) / "child.py"
        script.write_text(body, encoding="utf-8")
        session = ClientSession(sys.executable, [str(script)], model)
        self.addCleanup(session.stop)
        session.start()
        return session

    def test_both_pipe_drain_and_buffer_bounds(self):
        records = [start_record()] + [sample_record(bytes([index])) for index in range(200)] + [summary_record()]
        body = "import os\nos.write(2,b'e'*1000000)\nos.write(1," + repr(b"".join(map(encode, records))) + ")\n"
        session = self.python_session(body, StreamModel(history_limit=3))
        wait_until(lambda: not session.snapshot()["running"], timeout=8)
        state = session.snapshot()
        self.assertEqual(state["returncode"], 0)
        self.assertFalse(state["error"])
        self.assertLessEqual(len(state["stderr"]), MAX_STDERR_BYTES)
        self.assertEqual(state["rows"], (bytes([199]), bytes([198]), bytes([197])))

    def test_targeted_console_interrupt_keeps_summary_and_other_process_alive(self):
        with tempfile.TemporaryDirectory() as directory:
            ready = Path(directory) / "ready"
            body = ("import json,signal,time\nfrom pathlib import Path\n"
                    "def stopped(*_):\n print(" + repr(json.dumps(summary_record())) + ",flush=True);raise SystemExit(0)\n"
                    "signal.signal(signal.SIGBREAK,stopped)\n"
                    "Path(" + repr(str(ready)) + ").touch()\n"
                    "while True:time.sleep(.01)\n")
            unrelated = spawn_owned([sys.executable, "-c", "import time;time.sleep(30)"],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.addCleanup(lambda: (unrelated.kill(), unrelated.wait(timeout=3)))
            session = self.python_session(body)
            wait_until(ready.exists)
            session.stop()
            state = session.snapshot()
            self.assertFalse(state["running"])
            self.assertFalse(state["forced_stop"])
            self.assertFalse(state["error"])
            self.assertFalse(state["summary"]["failed"])
            self.assertIsNone(unrelated.poll())

    def test_stubborn_busy_pipe_child_is_forced_and_reaped(self):
        with tempfile.TemporaryDirectory() as directory:
            ready = Path(directory) / "ready"
            body = ("import os,signal\nfrom pathlib import Path\n"
                    "signal.signal(signal.SIGBREAK,signal.SIG_IGN)\n"
                    "Path(" + repr(str(ready)) + ").touch()\n"
                    "data=" + repr(encode(sample_record())) + "\n"
                    "while True:\n os.write(1,data*100);os.write(2,b'busy'*1000)\n")
            session = self.python_session(body)
            wait_until(ready.exists)
            began = time.monotonic()
            session.stop()
            self.assertLess(time.monotonic() - began, 3)
            state = session.snapshot()
            self.assertFalse(state["running"])
            self.assertTrue(state["forced_stop"])
            self.assertIn("forced termination", state["error"])
            self.assertFalse(session._thread.is_alive())


if __name__ == "__main__":
    unittest.main()
