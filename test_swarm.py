import io
import json
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import swarm
from test_blueprint import fixture


class Workflow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = tmp.name + "/test.sqlite"
        self.connect()

    def connect(self):
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        swarm.initialize(self.db)

    def mission(self):
        with patch("swarm.commander", return_value=fixture()), \
                patch("swarm.leader", side_effect=['{"tasks":["a.py | endpoint"]}',
                                                   '{"tasks":["b.py | button"]}']) as lead:
            mid = swarm.plan(self.db, "add search", "abc")
            self.assertIn("endpoint", lead.call_args.args[0])
            return mid

    def test_plan_corrects_bad_commander_and_leader_responses(self):
        with patch("swarm.commander", side_effect=["{}", fixture()]) as commander, patch(
                "swarm.leader", side_effect=['{"tasks":["b.py | wrong"]}',
                    '{"tasks":["a.py | correct"]}', '{"tasks":["b.py | second"]}']) as lead:
            mid = swarm.plan(self.db, "build", "abc")
        self.assertEqual(commander.call_count, 2)
        self.assertEqual(lead.call_count, 3)
        self.assertEqual(len(swarm.memory(self.db, mid)["tasks"]), 2)

    def test_restart_and_review(self):
        mid = self.mission()
        swarm.report(self.db, mid, 1, "GET /search passed")
        self.db.close()
        self.connect()
        brief = swarm.handoff(swarm.memory(self.db, mid))
        self.assertIn("task 2", brief)
        self.assertIn("GET /search passed", brief)
        swarm.report(self.db, mid, 2, "UI passed")
        with patch("swarm.commander", return_value="accept") as codex:
            swarm.review(self.db, mid)
            self.assertIn("UI passed", codex.call_args.args[0])
        self.assertEqual(swarm.memory(self.db, mid)["verdict"], "accept")

    def test_order(self):
        mid = self.mission()
        with self.assertRaises(ValueError):
            swarm.report(self.db, mid, 2, "premature")
        with self.assertRaises(ValueError):
            swarm.review(self.db, mid)
        swarm.report(self.db, mid, 1, "done")
        with self.assertRaises(ValueError):
            swarm.report(self.db, mid, 1, "duplicate")

    def test_invalid_plan_is_atomic(self):
        with patch("swarm.commander", return_value=fixture()), \
                patch("swarm.leader", side_effect=['{"tasks":["a.py | ok"]}', '{"tasks":[]}', '{"tasks":[]}']):
            with self.assertRaises(ValueError):
                swarm.plan(self.db, "goal", "abc")
        self.assertEqual(self.db.execute("SELECT count(*) FROM missions").fetchone()[0], 0)

    def test_gemini_request(self):
        response = {"candidates": [{"content": {"parts": [{"text": "answer"}]}}]}
        with patch.dict("os.environ", GEMINI_API_KEY="fake", GEMINI_MODEL="gemini-3.1-pro-preview"), \
                patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(response).encode())) as send:
            self.assertEqual(swarm.leader("brief"), "answer")
            request = send.call_args.args[0]
            self.assertNotIn("fake", request.full_url)
            self.assertEqual(request.get_header("X-goog-api-key"), "fake")

    def test_codex_environment(self):
        with patch.dict("os.environ", GEMINI_API_KEY="fake"), \
                patch("shutil.which", return_value="codex"), patch("subprocess.run") as run:
            swarm.commander("goal")
            self.assertNotIn("GEMINI_API_KEY", run.call_args.kwargs["env"])
            self.assertIn("read-only", run.call_args.args[0])
            self.assertEqual(run.call_args.kwargs["input"], "goal")

    def test_flash_quota(self):
        error = swarm.urllib.error.HTTPError("url", 429, "quota", {}, None)
        with patch.dict("os.environ", GEMINI_API_KEY="fake", GEMINI_MODEL="gemini-3.5-flash-lite"), \
                patch("urllib.request.urlopen", side_effect=error) as send:
            with self.assertRaisesRegex(ValueError, "Gemini gemini-3.5-flash-lite HTTP 429"):
                swarm.leader("brief")
            send.assert_called_once()

    def test_transient_service_error(self):
        error = swarm.urllib.error.HTTPError("url", 503, "busy", {}, None)
        body = b'{"candidates":[{"content":{"parts":[{"text":"ok"}]}}]}'
        with patch.dict("os.environ", GEMINI_API_KEY="fake", GEMINI_MODEL="gemini-3.5-flash-lite"), \
                patch("urllib.request.urlopen", side_effect=[error, io.BytesIO(body)]), \
                patch("time.sleep") as wait:
            self.assertEqual(swarm.leader("brief"), "ok")
            wait.assert_called_once_with(2)

    def test_resume_planning(self):
        with patch("swarm.commander", return_value=fixture()) as codex, \
                patch("swarm.leader", side_effect=['{"tasks":["a.py | one"]}', ValueError("busy"),
                                                  '{"tasks":["b.py | two"]}']) as lead:
            with self.assertRaises(ValueError):
                swarm.plan(self.db, "goal", "abc")
            mid = swarm.plan(self.db, "goal", "abc")
            codex.assert_called_once()
            self.assertEqual(lead.call_count, 3)
            self.assertEqual(len(swarm.memory(self.db, mid)["tasks"]), 2)
            self.assertIsNone(self.db.execute("SELECT * FROM drafts").fetchone())
