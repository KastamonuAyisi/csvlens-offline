"""Synthetic export fault and completion contract regressions."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import csvlens

FILES = {"cleaned.csv", "issues.csv", "summary.json", "report.html", "COMPLETE.json"}


class BrokenOutput(io.StringIO):
    def write(self, text):
        raise BrokenPipeError("synthetic stdout write failure")


class ExportCompletionTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        base = Path(root.name)
        self.src = base / "synthetic.csv"
        self.src.write_text("record_id,category,date,amount,note\nA,Alpha,2027-01-01,10.25,hello\n", encoding="utf-8")
        self.dest = base / "out"
        self.marker = self.dest / "COMPLETE.json"
        self.args = ["audit", str(self.src), "--schema", str(Path(__file__).resolve().parents[1] / "schema.json"), "--allow-group-labels", "--export", str(self.dest)]

    def invoke(self, output=None, args=None):
        if output is None:
            output = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(err):
            rc = csvlens.main(self.args if args is None else args)
        return rc, output.getvalue(), err.getvalue()

    def check_complete_artifacts(self):
        self.assertEqual({p.name for p in self.dest.iterdir()}, FILES)
        marker = json.loads((self.dest / "COMPLETE.json").read_text())
        summary = json.loads((self.dest / "summary.json").read_text())
        self.assertEqual((marker["status"], marker["accepted"], marker["rejected"]), ("complete", 1, 0))
        self.assertEqual((summary["accepted"], summary["rejected"]), (1, 0))

    def write(self, text):
        raise BrokenPipeError("synthetic stdout write failure")


    def test_stdout_failure_after_export_reports_committed_files(self):
        rc, _, err = self.invoke(BrokenOutput())
        self.assertEqual(rc, 2)
        self.check_complete_artifacts()
        self.assertEqual(err, "ERROR: Export completed; could not write summary to stdout. Output files retained.\n")


    def test_successful_summary_matches_export(self):
        rc, out, err = self.invoke()
        self.assertEqual((rc, err), (0, ""))
        self.check_complete_artifacts()
        self.assertTrue(json.loads(out)["export_complete"])


    def test_export_failure_before_commit_keeps_existing_diagnostic(self):
        with patch.object(csvlens, "export_report", side_effect=OSError("synthetic pre-commit failure")):
            rc, out, err = self.invoke()
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("no completed export", err)
        self.assertFalse(self.dest.exists())


    def test_readonly_stdout_failure_is_not_reported_as_export(self):
        rc, _, err = self.invoke(BrokenOutput(), self.args[:-2])
        self.assertEqual(rc, 2)
        self.assertIn("no completed export", err)
        self.assertFalse(self.dest.exists())


    def test_failed_marker_write_does_not_leave_final_marker(self):
        original_dump = json.dump
        def write_then_fail(obj, stream, *a, **kw):
            if Path(stream.name).name == "COMPLETE.json":
                stream.write('{"status":')
                raise OSError("synthetic late write failure")
            return original_dump(obj, stream, *a, **kw)
        with patch("csvlens.json.dump", write_then_fail):
            self.assertEqual(self.invoke()[0], 2)
        self.assertFalse((self.dest/"COMPLETE.json").exists(), "failed write left final marker")


    def test_failed_marker_chmod_does_not_leave_final_marker(self):
        original_chmod = Path.chmod
        def fail_final_marker(path, mode, *a, **kw):
            if path.name == "COMPLETE.json":
                raise OSError("synthetic permission failure")
            return original_chmod(path, mode, *a, **kw)
        with patch.object(Path, "chmod", fail_final_marker):
            self.assertEqual(self.invoke()[0], 2)
        self.assertFalse((self.dest/"COMPLETE.json").exists(), "failed chmod left valid-looking final marker")


    def test_exclusive_marker_open_does_not_delete_other_marker(self):
        orig = Path.open
        existing = b"prior synthetic marker"
        def collide(path, mode="r", *a, **kw):
            if path.name == "COMPLETE.json" and mode == "x":
                with orig(path, "xb") as f:
                    f.write(existing)
            return orig(path, mode, *a, **kw)
        with patch.object(Path, "open", collide):
            self.assertEqual(self.invoke()[0], 2)
        self.assertEqual((self.dest / "COMPLETE.json").read_bytes(), existing)


    def test_existing_output_is_neither_overwritten_nor_deleted(self):
        self.assertEqual(self.invoke()[0], 0)
        before = {x.name: x.read_bytes() for x in self.dest.iterdir()}
        self.assertEqual(self.invoke()[0], 2)
        self.assertEqual({x.name: x.read_bytes() for x in self.dest.iterdir()}, before)


    def test_output_chmod_failure_before_marker(self):
        original = Path.chmod
        def fail_summary(path, mode, *a, **kw):
            if path.name == "summary.json":
                raise OSError("synthetic summary permission failure")
            return original(path, mode, *a, **kw)
        with patch.object(Path, "chmod", fail_summary):
            self.assertEqual(self.invoke()[0], 2)
        self.assertFalse((self.dest / "COMPLETE.json").exists())


    def test_marker_serialization_failure_does_not_leave_final_marker(self):
        original = json.dump
        def fail_marker(obj, stream, *a, **kw):
            if Path(stream.name).name == "COMPLETE.json":
                stream.write('{"status":')
                raise TypeError("synthetic serialization failure")
            return original(obj, stream, *a, **kw)
        with patch("csvlens.json.dump", fail_marker):
            self.assertEqual(self.invoke()[0], 2)
        self.assertFalse((self.dest / "COMPLETE.json").exists())


    def test_marker_close_error_is_cleaned_up(self):
        orig = Path.open
        class CloseError:
            def __init__(self, handle):
                self.handle = handle
            def __enter__(self):
                return self.handle.__enter__()
            def __exit__(self, *args):
                self.handle.__exit__(*args)
                raise OSError("synthetic marker close failure")
        def fail_close(path, mode="r", *a, **kw):
            handle = orig(path, mode, *a, **kw)
            return CloseError(handle) if path == self.marker and mode == "x" else handle
        with patch.object(Path, "open", fail_close):
            code, _, err = self.invoke()
        self.assertEqual(code, 2)
        self.assertFalse(self.marker.exists())
        self.assertIn("no completed export", err)


    def test_cleanup_failure_means_marker_cannot_prove_completion(self):
        orig_dump, orig_unlink = json.dump, Path.unlink
        def fail_dump(obj, stream, *a, **kw):
            if Path(stream.name) == self.marker:
                stream.write('{"status":')
                raise OSError("synthetic write failure")
            return orig_dump(obj, stream, *a, **kw)
        def fail_unlink(path, *a, **kw):
            if path == self.marker:
                raise OSError("synthetic cleanup failure")
            return orig_unlink(path, *a, **kw)
        with patch("csvlens.json.dump", fail_dump), patch.object(Path, "unlink", fail_unlink):
            code, _, err = self.invoke()
        self.assertEqual(code, 2)
        # Cleanup itself may fail. A lingering marker is not proof of completion;
        # stronger future cleanup that removes it is also acceptable.
        if self.marker.exists():
            with self.assertRaises(json.JSONDecodeError):
                json.loads(self.marker.read_text())
        self.assertIn("no completed export", err)
