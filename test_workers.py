import os
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import swarm
import workers


class Integration(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(tmp.name)
        swarm.git("init", "-b", "main")
        swarm.git("config", "user.name", "test")
        swarm.git("config", "user.email", "test@example.com")
        swarm.git("commit", "--allow-empty", "-m", "base")
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        swarm.initialize(self.db)
        self.args = SimpleNamespace(action="run", goal="demo", jobs=2, test="syntax",
                                    review=False, groq_free=False)
        for mock in (patch.dict(os.environ, SWARM_DIRECT="0", OPENROUTER_API_KEY="fake", GEMINI_API_KEY="fake",
                                GEMINI_MODEL="fake", GROQ_API_KEY="fake"),
                     patch("quality.inspect_patch", return_value=(True, "verified")),
                     patch("quality.final", return_value=(True, "verified")),
                     patch("workers.shutil.which", return_value="aider"),
                     patch("swarm.commander", return_value='{"teams":["lib","ui"]}'),
                     patch("swarm.leader", side_effect=['{"tasks":["a.py | library"]}',
                                                       '{"tasks":["b.py | ui"]}'])):
            mock.start()
            self.addCleanup(mock.stop)

    def test_parallel_retry(self):
        def edit(root, paths, prompt, route):
            path = root / paths[0]
            path.write_text("x = 3" if path.exists() else "x =")
        with patch("workers.edit", side_effect=edit):
            workers.execute(self.db, self.args, swarm)
        self.assertEqual(swarm.git("diff", "--name-only", "main"), "a.py\nb.py")
        self.assertEqual(swarm.git("status", "--porcelain"), "")
        self.assertEqual(swarm.git("worktree", "list").count("[swarm/"), 1)
        self.assertTrue(all("attempt 2" in t["report"] for t in swarm.memory(self.db, 1)["tasks"]))

    def test_resume(self):
        def edit(root, paths, prompt, route):
            if paths == ["b.py"]:
                raise ValueError("quota")
            (root / paths[0]).write_text("x = 1")
        with patch("workers.edit", side_effect=edit), self.assertRaisesRegex(ValueError, "paused"):
            workers.execute(self.db, self.args, swarm)
        self.assertEqual(swarm.pending(swarm.memory(self.db, 1))["id"], 2)
        self.args.action = "resume"
        self.args.mission = 1
        with patch("workers.edit", side_effect=lambda r,p,*a: (r/p[0]).write_text("x=2")):
            workers.execute(self.db, self.args, swarm)
        self.assertIsNone(swarm.pending(swarm.memory(self.db, 1)))

    def test_paths_and_routes(self):
        for name in ["../x", ".env", "C:/file", "key.pem", ".github/jobs", "/tmp/a", "-arg"]:
            with self.assertRaises(ValueError):
                workers.targets({"assignment": name + " | bad"})
        self.assertEqual(workers.routes(self.args), [("openrouter/openrouter/free","OPENROUTER_API_KEY")])
        self.assertNotIn("GEMINI_API_KEY", workers.env())

    def test_adapter(self):
        def fake(args, cwd, env, **kwargs):
            self.assertNotIn("GEMINI_API_KEY", env)
            self.assertNotIn("GROQ_API_KEY", env)
            self.assertIn("--no-git", args)
            (cwd/"example.py").write_text("x=1")
            (cwd/"other").write_text("ignore")
            return SimpleNamespace(returncode=0)
        with patch("workers.subprocess.run", side_effect=fake):
            workers.edit(Path.cwd(), ["example.py"], "test", workers.routes(self.args)[0])
        self.assertFalse(Path("other").exists())
        self.assertTrue(Path("example.py").exists())

    def test_free_retry(self):
        import io
        import json
        def send(req, **kwargs):
            body = json.loads(req.data)
            self.assertEqual(body["model"], "openrouter/free")
            files = json.loads(body["messages"][1]["content"])["files"]
            edits = json.dumps({name: "x=1" for name in files})
            return io.BytesIO(json.dumps({"choices":[{"message":{"content":edits}}]}).encode())
        with patch("workers.edit", side_effect=workers.AdapterError("no edits")), \
                patch("urllib.request.urlopen", side_effect=send):
            workers.execute(self.db, self.args, swarm)
        self.assertEqual(Path("a.py").read_text(), "x=1")

    def test_diagnostics_and_scope(self):
        import io
        proc = SimpleNamespace(stdout=b"secret", stderr=b"rate limit", returncode=1)
        self.assertEqual(str(workers.aider_failure(proc)), "Aider reported rate limit")
        response = io.BytesIO(b'{"choices":[{"message":{"content":"{\\"other\\":\\"bad\\"}"}}]}')
        with patch("urllib.request.urlopen", return_value=response), self.assertRaisesRegex(ValueError, "scope"):
            workers.direct_edit(Path.cwd(), ["a.py"], "test", workers.routes(self.args)[0])
        self.assertFalse(Path("other").exists())

    def test_compact_edits(self):
        root = Path.cwd()
        Path("a.py").write_text("x=1")
        route = workers.routes(self.args)[0]
        with patch("workers.request_file", side_effect=[{"a.py":[["x=1","x=2"]]},
                                                        ValueError("truncated")]):
            with self.assertRaisesRegex(ValueError, "truncated"):
                workers.direct_edit(root, ["a.py","b.py"], "task", route)
        self.assertEqual(Path("a.py").read_text(), "x=1")
        with patch("workers.request_file", side_effect=[{"a.py":[["x=1","x=2"]]}, {"b.py":"y=3"}]):
            workers.direct_edit(root, ["a.py","b.py"], "task", route)
        self.assertEqual(Path("a.py").read_text(), "x=2")
        self.assertEqual(Path("b.py").read_text(), "y=3")

    def test_direct_mode_retries_without_aider(self):
        self.args.jobs = 1
        with patch.dict(os.environ, SWARM_DIRECT="1"), patch("workers.edit") as aider, \
                patch("workers.request_file", side_effect=[ValueError("truncated"),
                                                         {"a.py":"x=1"}, {"b.py":"y=2"}]):
            workers.execute(self.db, self.args, swarm)
            aider.assert_not_called()
            self.assertIsNone(swarm.pending(swarm.memory(self.db, 1)))

    def test_both_revision_levels(self):
        self.args.jobs = 1
        def edit(root, paths, prompt, route):
            (root / paths[0]).write_text("x=" + str(edit.count))
            edit.count += 1
        edit.count = 1
        with patch("workers.edit", side_effect=edit), \
                patch("quality.inspect_patch", side_effect=[(False,"fix"), (True,"ok"),
                                                          (True,"ok"), (True,"ok")]), \
                patch("quality.final", side_effect=[(False,"bad layout"), (True,"good")]), \
                patch("quality.revisions", return_value=[(1,1,"fix","a.py | revise")]):
            workers.execute(self.db, self.args, swarm)
        state = swarm.memory(self.db, 1)
        self.assertEqual(len(state["tasks"]), 3)
        self.assertTrue(state["verdict"].startswith("APPROVED "))
        self.assertEqual(Path("a.py").read_text(), "x=4")

    def test_revision_limit(self):
        self.args.rounds = 0
        with patch("workers.edit", side_effect=lambda r,p,*a: (r/p[0]).write_text("x=1")), \
                patch("quality.final", return_value=(False, "missing feature")), \
                self.assertRaisesRegex(ValueError, "exhausted"):
            workers.execute(self.db, self.args, swarm)
        self.assertTrue(swarm.memory(self.db, 1)["verdict"].startswith("REJECTED "))

    def test_numbered_retry(self):
        Path("index.html").write_bytes(b"<input>\r\n<input>\r\n")
        swarm.git("add", "index.html")
        swarm.git("commit", "-m", "fixture")
        task = dict(id=5, assignment="index.html | label second", brief="label")
        replies = [{"index.html":[["<input>", "bad"]]},
                   {"index.html":[[2,2,"<label>Amount</label>\n<input>"]]}]
        with patch.dict(os.environ, SWARM_DIRECT="1"), \
                patch("workers.request_file", side_effect=replies) as send:
            patch_bytes, note = workers.worker(swarm.git("rev-parse","HEAD"),
                dict(tasks=[], goal="test"), task, self.args)
        self.assertTrue(send.call_args.kwargs["numbered"])
        self.assertIn(b"+<label>Amount</label>", patch_bytes)
        self.assertIn("attempt 2", note)
        self.assertNotIn("bad", Path("index.html").read_text())

    def test_numbered_ranges(self):
        self.assertEqual(workers.numbered_edit("a\r\nb\r\nc", [[3,3,"z"],[1,1,"x\ny"]]),
                         "x\r\ny\r\nb\r\nz")
        for changes in ([[0,1,"x"]], [[2,3,"x"]], [[1,2,"x"],[2,2,"y"]], [[True,1,"x"]]):
            with self.assertRaises(ValueError):
                workers.numbered_edit("a\nb", changes)
