"""Handler-level tests for the skill-decider plugin.

Run: /usr/bin/python3 -m unittest discover -s tests -v
"""

import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN_ROOT))

import tools  # noqa: E402
from scripts import _skill_common as common  # noqa: E402
from scripts import skill_decider, skill_summarizer  # noqa: E402

SUMMARY = (
    "This skill covers spreadsheet conversion, invoice extraction and emailing. Use it when "
    "the user asks to turn documents into worksheets, join rows, clean columns, or send the "
    "result by mail. It owns tabular transformation and delivery, not document authoring or "
    "PDF layout. Do not use it for writing prose, building slide decks, or editing images."
)


class Stub(BaseHTTPRequestHandler):
    mode = "default"

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        options = payload["options"]
        probabilities = [0.004] * len(options)
        if Stub.mode == "nomatch":
            probabilities = [0.01] * len(options)
        elif len(options) > 1:
            probabilities[1] = 0.90
        body = json.dumps({"options": options, "probabilities": probabilities}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def write_skill(home: Path, relative: str, name: str, description: str) -> None:
    path = home / "skills" / relative / "SKILL.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n\nBody.\n", encoding="utf-8"
    )


class PluginToolsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.endpoint = f"http://127.0.0.1:{cls.server.server_port}/v1/decide"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        Stub.mode = "default"
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"
        write_skill(self.home, "alpha", "alpha", "Alpha skill for spreadsheets and xlsx conversion.")
        write_skill(self.home, "category/beta", "beta", "Beta skill for PDF layout and merging.")
        (self.home / "config.yaml").write_text("skills:\n  disabled: []\n", encoding="utf-8")
        self._old_home = os.environ.get("HERMES_HOME")
        os.environ["HERMES_HOME"] = str(self.home)
        common.set_data_dir(self.home / "plugin-data")
        tools._FORCE_DATA_DIR = self.home / "plugin-data"
        tools._FORCE_SETTINGS = {
            "protocol": "decide", "endpoint": self.endpoint, "model": "jev-latest",
            "api_key": "", "autotrust_api_key": "", "timeout_s": 10,
        }
        # Seed both summaries through the tool path, exercising next-pending save.
        for _ in range(2):
            saved = skill_summarizer.save(SUMMARY)
            self.assertIn("saved", saved)

    def tearDown(self):
        tools._FORCE_SETTINGS = None
        tools._FORCE_DATA_DIR = None
        common.set_data_dir(None)
        if self._old_home is None:
            os.environ.pop("HERMES_HOME", None)
        else:
            os.environ["HERMES_HOME"] = self._old_home
        self.tmp.cleanup()

    def call(self, payload):
        return json.loads(tools.handle_top_skills(payload))

    def test_top_skills_returns_name_and_frontmatter_description(self):
        result = self.call({"query": "convert these invoices to xlsx and email them"})
        self.assertTrue(result["ok"])
        self.assertFalse(result["none"])
        self.assertEqual(result["skills"][0]["name"], "alpha")
        self.assertEqual(result["skills"][0]["description"],
                         "Alpha skill for spreadsheets and xlsx conversion.")
        runs = sorted((self.home / "plugin-data" / "results").iterdir())
        self.assertTrue(runs)
        files = sorted(p.name for p in runs[-1].iterdir())
        self.assertEqual(files, ["distribution.png", "prompt.md", "results.csv"])

    def test_status_counts(self):
        result = json.loads(tools.handle_set_skills({"action": "status"}))
        self.assertEqual(result, {"ok": True, "total": 2, "summarized": 2,
                                  "unsummarized": 0, "stale": 0})
        self.assertEqual(json.loads(tools.handle_set_skills({"action": "next"}))["pending"], [])

    def test_edited_skill_gates_and_save_without_name_repairs_it(self):
        path = self.home / "skills" / "alpha" / "SKILL.md"
        path.write_text("---\nname: alpha\ndescription: edited\n---\n\nChanged.\n", encoding="utf-8")
        gate = self.call({"query": "convert files"})
        self.assertEqual(gate["code"], 5)
        self.assertIn("set_skills", gate["error"])
        status = json.loads(tools.handle_set_skills({"action": "status"}))
        self.assertEqual(status["stale"], 1)
        pending = json.loads(tools.handle_set_skills({"action": "next"}))["pending"]
        self.assertEqual(pending[0]["name"], "alpha")
        self.assertTrue(pending[0]["stale"])
        saved = json.loads(tools.handle_set_skills({"action": "save", "summary": SUMMARY}))
        self.assertEqual(saved["saved"], "alpha")
        self.assertTrue(self.call({"query": "convert files"})["ok"])

    def test_save_by_name_and_reset(self):
        saved = json.loads(tools.handle_set_skills({"action": "save", "name": "beta", "summary": SUMMARY}))
        self.assertEqual(saved["saved"], "beta")
        self.assertEqual(json.loads(tools.handle_set_skills({"action": "reset", "name": "beta"}))["reset"], "beta")
        gate = self.call({"query": "convert files"})
        self.assertEqual(gate["code"], 5)
        self.assertEqual(json.loads(tools.handle_set_skills({"action": "status"}))["unsummarized"], 1)

    def test_none_when_everything_is_below_the_threshold(self):
        Stub.mode = "nomatch"
        result = self.call({"query": "convert files"})
        self.assertTrue(result["ok"])
        self.assertTrue(result["none"])
        self.assertEqual(result["skills"], [])

    def test_missing_query_and_unknown_action(self):
        self.assertEqual(self.call({})["code"], 1)
        self.assertEqual(json.loads(tools.handle_set_skills({"action": "bogus"}))["code"], 1)
        self.assertEqual(json.loads(tools.handle_set_skills(
            {"action": "save", "name": "alpha", "summary": "too short"}))["code"], 2)
        self.assertEqual(json.loads(tools.handle_set_skills(
            {"action": "save", "summary": SUMMARY}))["code"], 3)

    def test_check_available_requires_a_key_for_systemone(self):
        self.assertTrue(tools.check_available())
        tools._FORCE_SETTINGS = dict(tools._FORCE_SETTINGS, protocol="systemone", api_key="")
        self.assertFalse(tools.check_available())
        tools._FORCE_SETTINGS = dict(tools._FORCE_SETTINGS, protocol="systemone", api_key="test")
        self.assertTrue(tools.check_available())


if __name__ == "__main__":
    unittest.main()
