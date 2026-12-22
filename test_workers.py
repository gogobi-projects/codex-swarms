import os
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import swarm
from test_blueprint import fixture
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
                     patch("workers.urllib.request.urlopen", side_effect=AssertionError("Unexpected network request")),
                     patch("routing.fetch", side_effect=AssertionError("Unexpected direct request")),
                     patch("workers.shutil.which", return_value="aider"),
                     patch("swarm.commander", return_value=fixture()),
                     patch("swarm.leader", side_effect=['{"tasks":["a.py | library"]}',
                                                       '{"tasks":["b.py | ui"]}'])):
            mock.start()
            self.addCleanup(mock.stop)

    def test_local_node_suite(self):
        Path("tests").mkdir()
        path = Path("tests/test_app.js")
        for code, expected in [("", "no passing"), ("test.skip('skip',()=>{})","no passing"),
                               ("test('draft lost',()=>{throw Error('not for prompt')})","draft lost")]:
            path.write_text("const test=require('node:test');" + code)
            with self.assertRaisesRegex(ValueError, expected) as err:
                workers.verify_local(Path.cwd(), "node")
            self.assertNotIn("not for prompt", str(err.exception))
        path.write_text("require('node:test')('draft kept',()=>{})")
        self.assertEqual(workers.verify_local(Path.cwd(), "node"), "node: 1/1 passed")

    def test_local_python_suite(self):
        Path("tests").mkdir()
        path = Path("tests/test_example.py")
        path.write_text("import unittest\nclass T(unittest.TestCase):\n def test_x(self): self.fail()")
        with self.assertRaisesRegex(ValueError, "test_x"):
            workers.verify_local(Path.cwd(), "python")
        path.write_text(path.read_text().replace("self.fail()", "pass"))
        self.assertEqual(workers.verify_local(Path.cwd(), "python"), "python: 1/1 passed")

    def test_new_test_in_snapshot_before_review(self):
        import subprocess
        real = subprocess.run
        calls = []
        def run(cmd, **kwargs):
            if cmd[0] != "docker":
                return real(cmd, **kwargs)
            self.assertIn("--network=none", cmd)
            root = Path(cmd[cmd.index("-v")+1].removesuffix(":/src:ro"))
            self.assertTrue((root / "tests/test_new.js").is_file())
            self.assertFalse((root / "private.txt").exists())
            calls.append("suite")
            return real(cmd[cmd.index("node"):], cwd=root, capture_output=True)
        def edit(root, paths, prompt, route):
            (root / "tests").mkdir(exist_ok=True)
            (root / "private.txt").write_text("untracked")
            (root / paths[0]).write_text("require('node:test')('keeps history',()=>{throw Error('x')})")
            if calls:
                self.assertIn("keeps history", prompt)
        self.args.test = "node"
        job = dict(id=8,assignment="tests/test_new.js | test history",brief="test")
        with patch("workers.subprocess.run",side_effect=run), patch("workers.edit",side_effect=edit), patch(
                "quality.inspect_patch") as review:
            outcome = workers.reviewed_worker("HEAD",dict(goal="demo",tasks=[]),job,self.args,swarm)
        self.assertIsInstance(outcome, ValueError)
        self.assertIn("keeps history", str(outcome))
        self.assertEqual(calls, ["suite","suite"])
        review.assert_not_called()
        self.assertEqual(swarm.git("status","--porcelain"),"")

    def test_noop_goes_to_verification_once(self):
        Path("a.py").write_text("x=1")
        swarm.git("add", "a.py")
        swarm.git("commit", "-m", "source")
        task = dict(id=1, assignment="a.py | library", brief="lib", report=None)
        with patch.dict(os.environ, SWARM_DIRECT="1"), patch(
                "workers.request_file", return_value={"a.py": []}) as request:
            with self.assertRaisesRegex(ValueError, "No changes returned"):
                workers.worker("HEAD", dict(goal="demo", tasks=[task]), task, self.args)
            request.assert_called_once()

    def test_resume_saved_rejection(self):
        self.args.rounds = 0
        with patch("workers.edit", side_effect=lambda r,p,*a: (r/p[0]).write_text("x=1")), patch(
                "quality.final", return_value=(False, "fix a")), self.assertRaisesRegex(ValueError, "exhausted"):
            workers.execute(self.db, self.args, swarm)
        self.args.action, self.args.mission, self.args.rounds = "resume", 1, 1
        with patch("quality.revisions", return_value=[(1,1,"scope","a.py | fix")]) as revise, patch(
                "workers.edit", side_effect=lambda r,p,*a: (r/p[0]).write_text("x=2")), patch(
                "quality.final", return_value=(True, "ok")) as final:
            workers.execute(self.db, self.args, swarm)
            final.assert_called_once()
            self.assertEqual(revise.call_args.args[-1], "fix a")
            self.assertEqual(Path("a.py").read_text(), "x=2")

    def test_resume_merged_fixes_and_team_commits(self):
        import quality
        self.args.rounds = 0
        with patch("workers.edit", side_effect=lambda r,p,*a: (r/p[0]).write_text("x=1")), patch(
                "quality.final", return_value=(False, "Three blockers in a.py")), self.assertRaisesRegex(
                ValueError, "exhausted"):
            workers.execute(self.db, self.args, swarm)
        self.args.action, self.args.mission, self.args.rounds = "resume", 1, 1
        fixes = '{"tasks":["a.py | preserve input","a.py | atomic append","a.py | safe cents"]}'
        with patch("swarm.leader", return_value=fixes), patch("workers.edit",
                side_effect=lambda r,p,*a: (r/p[0]).write_text("x=2")) as edit:
            workers.execute(self.db, self.args, swarm)
        edit.assert_called_once()
        state = swarm.memory(self.db, 1)
        self.assertEqual(len(state["tasks"]), 3)
        for detail in ("preserve input", "atomic append", "safe cents"):
            self.assertIn(detail, state["tasks"][-1]["assignment"])
        state["tasks"].append(dict(id=4, team=2, assignment="b.py | verify",
                                   report="Already satisfied: ok " + swarm.git("rev-parse","HEAD")))
        evidence = quality.team_evidence(swarm, state)
        self.assertEqual([t["task"] for t in evidence[1]["contributions"]], [1,3])
        self.assertEqual(evidence[2]["commit_count"], 1)
        self.assertEqual(evidence[2]["unconfirmed"], [4])
        self.assertEqual(evidence[1]["contributions"][-1]["commit"], swarm.git("rev-parse","HEAD")[:12])
        self.assertTrue(state["verdict"].startswith("APPROVED "))

    def test_review_sees_candidate_and_unchanged_helper(self):
        original = "def reset():\n    return True\n" + "# gap\n"*12 + "def submit(): return None\n"
        Path("a.py").write_text(original)
        Path("unassigned.py").write_text("private_marker=1")
        swarm.git("add", ".")
        swarm.git("commit", "-m", "base")
        job = dict(id=27, assignment="a.py | call reset", brief="edit")
        def edit(root, *args):
            (root/"a.py").write_text(original.replace("return None","return reset()"))
        def verify(api, state, task, diff, note):
            self.assertNotIn(b"return True", diff)
            self.assertEqual(set(task["_review_files"]), {"a.py"})
            candidate = task["_review_files"]["a.py"]
            self.assertIn("def reset():\n    return True", candidate)
            self.assertIn("return reset()", candidate)
            self.assertEqual(Path("a.py").read_text(), original)
            return True, "ok"
        with patch("workers.edit", side_effect=edit), patch("quality.inspect_patch", side_effect=verify):
            _, _, decision = workers.reviewed_worker("HEAD", dict(goal="demo",tasks=[]),
                                                      job, self.args, swarm)
            self.assertTrue(decision[0])

    def test_slow_team_does_not_block_retry_or_followup(self):
        import threading
        followup = threading.Event()
        attempts = []
        def edit(root, paths, prompt, route):
            if paths == ["b.py"]:
                self.assertTrue(followup.wait(8), "Independent follow-up was blocked")
            elif paths == ["style.css"]:
                self.assertTrue((root/"a.py").exists(), "Follow-up ran before prerequisite")
                followup.set()
            else:
                attempts.append(1)
            (root/paths[0]).write_text("x=1")
        def review(api, state, task, diff, note):
            if task["id"] == 1 and len(attempts) == 1:
                return False, "retry"
            return True, "ok"
        with patch("swarm.commander",return_value=fixture((("a.py","style.css"),("b.py",)))), patch(
                "workers.edit", side_effect=edit), patch("quality.inspect_patch",side_effect=review), patch(
                "swarm.leader", side_effect=['{"tasks":["a.py | a","style.css | style"]}',
                                             '{"tasks":["b.py | b"]}']):
            workers.execute(self.db, self.args, swarm)
        self.assertEqual(len(attempts), 2)
        self.assertEqual(swarm.git("rev-list","--count","main..HEAD"),"3")

    def test_review_deadline_restores_candidate(self):
        self.args.jobs = 1
        with patch("workers.edit",side_effect=lambda r,p,*a: (r/p[0]).write_text("x=1")), patch(
                "quality.inspect_patch",side_effect=[(True,"ok"),workers.metrics.LimitReached("expired")]),                 self.assertRaises(workers.metrics.LimitReached):
            workers.execute(self.db,self.args,swarm)
        self.assertTrue(Path("a.py").exists())
        self.assertFalse(Path("b.py").exists())
        self.assertEqual(swarm.git("status","--porcelain"),"")
        self.assertEqual(self.db.execute("SELECT task FROM pending_reviews").fetchone()[0],2)
        self.args.action, self.args.mission = "resume",1
        with patch("workers.edit",side_effect=AssertionError("generated twice")), patch(
                "quality.inspect_patch",return_value=(True,"ok")) as review:
            workers.execute(self.db,self.args,swarm)
        review.assert_called_once()
        self.assertEqual(Path("b.py").read_text(),"x=1")
        self.assertEqual(self.db.execute("SELECT count(*) FROM pending_reviews").fetchone()[0],0)

    def test_first_line_doctype(self):
        route = ("openrouter/openrouter/free","OPENROUTER_API_KEY")
        with patch("workers.request_file",return_value={"index.html":"!DOCTYPE html>\n<p>test</p>"}):
            workers.direct_edit(Path.cwd(),["index.html"],"new",route)
        self.assertEqual(Path("index.html").read_text(),"<!DOCTYPE html>\n<p>test</p>")

    def test_parallel_reviews(self):
        import threading
        rendezvous = threading.Barrier(2, timeout=4)

        def inspect(*args):
            rendezvous.wait()
            return True, "checked"

        with patch("workers.edit", side_effect=lambda r,p,*a: (r/p[0]).write_text("x=1")), patch(
                "quality.inspect_patch", side_effect=inspect):
            workers.execute(self.db, self.args, swarm)
        self.assertIsNone(swarm.pending(swarm.memory(self.db, 1)))
        self.assertEqual(swarm.git("status", "--porcelain"), "")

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
                patch("routing.fetch", side_effect=send):
            workers.execute(self.db, self.args, swarm)
        self.assertEqual(Path("a.py").read_text(), "x=1")

    def test_diagnostics_and_scope(self):
        import io
        proc = SimpleNamespace(stdout=b"secret", stderr=b"rate limit", returncode=1)
        self.assertEqual(str(workers.aider_failure(proc)), "Aider reported rate limit")
        response = io.BytesIO(b'{"choices":[{"message":{"content":"{\\"other\\":\\"bad\\"}"}}]}')
        with patch("routing.fetch", return_value=response), self.assertRaisesRegex(ValueError, "scope"):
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

    def test_partial_then_followup(self):
        import recovery
        self.args.jobs = 1
        def edit(root, paths, prompt, route):
            path = root / paths[0]
            path.write_text("x=1\ny=2" if path.exists() else "x=1")
        def inspect(api, state, task, patch_bytes, note):
            if task["id"] == 1 and "ANY part" not in task["assignment"]:
                return False, "missing y"
            return True, "correct"
        with patch("workers.edit", side_effect=edit), patch("quality.inspect_patch", side_effect=inspect), \
                patch("swarm.leader", side_effect=['{"tasks":["a.py | add x and y"]}',
                    '{"tasks":["b.py | ui"]}', '{"accepted":"x is defined","tasks":["a.py | add y"]}']):
            workers.execute(self.db, self.args, swarm)
        state = swarm.memory(self.db, 1)
        self.assertIn("partial", state["tasks"][0]["report"])
        self.assertEqual(Path("a.py").read_text(), "x=1\ny=2")
        self.assertEqual(len(state["tasks"]), 3)
        self.assertEqual(len(recovery.failures(self.db, state["tasks"][2])), 2)
        self.assertEqual(swarm.git("rev-list", "--count", "main..HEAD"), "3")

    def test_repeat_pauses_before_third_review(self):
        import recovery
        def inspect(api, state, task, patch_bytes, note):
            return task["team"] == 2, "missing feature"
        plan = '{"tasks":["a.py | retry x"]}'
        with patch("workers.edit", side_effect=lambda r,p,*a: (r/p[0]).write_text("x=1")), \
                patch("workers.direct_edit", side_effect=lambda r,p,*a: (r/p[0]).write_text("x=1")), \
                patch("quality.inspect_patch", side_effect=inspect), \
                patch("swarm.leader", side_effect=[plan,'{"tasks":["b.py | ui"]}',plan,plan,plan]), \
                patch("swarm.commander", side_effect=[fixture(),plan]) as codex:
            with self.assertRaisesRegex(ValueError,"paused"):
                workers.execute(self.db, self.args, swarm)
            self.assertEqual(codex.call_count, 1)
            self.assertTrue(any(e["action"] == "repeat" for e in recovery.history(self.db,1)))
            self.assertEqual(len(recovery.failures(self.db, dict(id=1))), 2)
        self.assertTrue(Path("b.py").exists())
        self.assertFalse(Path("a.py").exists())
        self.args.action, self.args.mission = "resume", 1
        with patch("workers.worker") as worker, self.assertRaisesRegex(ValueError,"paused"):
            workers.execute(self.db, self.args, swarm)
        worker.assert_not_called()
        self.args.retry_blocked = True
        with patch("workers.edit", side_effect=lambda r,p,*a: (r/p[0]).write_text("x=1")):
            workers.execute(self.db, self.args, swarm)
        self.assertTrue(Path("a.py").exists())
        self.assertEqual(recovery.history(self.db,1)[-1]["action"], "reset")

    def test_exhaustion_preserves_independent_work(self):
        import recovery
        versions = iter(range(10))
        def inspect(api, state, task, patch_bytes, note):
            return task["team"] == 2, "missing feature"
        plan = '{"tasks":["a.py | retry x"]}'
        with patch("workers.edit", side_effect=lambda r,p,*a: (r/p[0]).write_text(f"x={next(versions)}")), \
                patch("workers.direct_edit", side_effect=lambda r,p,*a: (r/p[0]).write_text(f"x={next(versions)}")), \
                patch("quality.inspect_patch", side_effect=inspect), \
                patch("swarm.leader", side_effect=[plan,'{"tasks":["b.py | ui"]}',plan,plan,plan]), \
                patch("swarm.commander", side_effect=[fixture(),plan]) as codex:
            with self.assertRaisesRegex(ValueError,"paused"):
                workers.execute(self.db, self.args, swarm)
            self.assertEqual(codex.call_count, 2)
        self.assertTrue(Path("b.py").exists())
        self.assertFalse(Path("a.py").exists())
        self.args.action, self.args.mission = "resume", 1
        with patch("workers.worker") as worker, self.assertRaisesRegex(ValueError,"paused"):
            workers.execute(self.db, self.args, swarm)
        worker.assert_not_called()
        self.args.retry_blocked = True
        with patch("workers.edit", side_effect=lambda r,p,*a: (r/p[0]).write_text(f"x={next(versions)}")):
            workers.execute(self.db, self.args, swarm)
        self.assertTrue(Path("a.py").exists())
        self.assertEqual(recovery.history(self.db,1)[-1]["action"], "reset")

    def test_failed_partial_verification(self):
        import recovery
        recovery.setup(self.db)
        task = dict(mission=1, id=1, team=1, report=None, assignment="a.py | x and y")
        with self.db:
            recovery.record(self.db, task, "failed", "missing")
        with patch("swarm.leader", return_value='{"accepted":"x","tasks":["a.py | fix y"]}'), \
                patch("quality.inspect_patch", return_value=(False,"unsafe")):
            action, _ = recovery.handle(self.db, swarm, dict(goal="demo",tasks=[task]),
                                        task, "missing", b"diff", "note")
        self.assertEqual(action, "retry")

    def test_redirect_pending_owner(self):
        import recovery
        recovery.setup(self.db)
        mid = swarm.plan(self.db, "demo", "base")
        task = swarm.memory(self.db, mid)["tasks"][0]
        with self.db:
            recovery.apply_plan(self.db, task, [(2,"scope","b.py | correct row order")], True)
        tasks = swarm.memory(self.db, mid)["tasks"]
        self.assertEqual(len(tasks), 2)
        self.assertIn("correct row order", tasks[1]["assignment"])

    def test_shared_last_retry(self):
        import recovery
        recovery.setup(self.db)
        mid = swarm.plan(self.db, "demo", "base")
        state = swarm.memory(self.db, mid)
        first, second = state["tasks"]
        with self.db:
            self.db.execute("INSERT INTO families VALUES(?,?)", (second["id"], first["id"]))
            for _ in range(5):
                recovery.record(self.db, first, "failed", "test")
        self.assertEqual(recovery.eligible(self.db, state, set()), [first])
        for task in (first, second):
            self.assertEqual(recovery.handle(self.db, swarm, state, task, "bad", b"", "")[0], "pause")
        self.assertEqual(len(recovery.failures(self.db, second)), 6)
        self.assertFalse(recovery.eligible(self.db, state, set()))

    def test_adaptive_worker_reassigns_without_flash(self):
        import routing
        models = ["sample/slow:free","sample/fast:free", routing.FREE]
        with tempfile.TemporaryDirectory() as tmp:
            history = Path(tmp)/"stats.sqlite"
            self.args._router = routing.Pool(models,history)
            task = dict(id=8,assignment="sample.py | implement",brief="code")
            with patch.dict(os.environ, SWARM_DIRECT="1"), patch(
                    "workers.request_file",side_effect=[routing.Deadline("timeout"),{"sample.py":"x=1"}]) as send:
                diff, note, verdict = workers.reviewed_worker(swarm.git("rev-parse","HEAD"),
                    dict(tasks=[],goal="demo"), task, self.args, swarm)
            self.assertTrue(verdict[0])
            self.assertIn(b"+x=1",diff)
            self.assertEqual([c.args[3][0] for c in send.call_args_list],
                             ["openrouter/"+name for name in models[:2]])
            self.assertEqual(routing.Pool(models,history).pick(".py"),models[1])

    def test_rate_limit_switches_to_opted_in_flash(self):
        import routing
        import urllib.error
        task = dict(id=8,assignment="sample.py | implement",brief="code")
        self.args.flash_retry = True
        error = urllib.error.HTTPError("https://invalid.invalid",429,"error",{"Retry-After":"120"},None)
        with patch.dict(os.environ, SWARM_DIRECT="1", GEMINI_MODEL="gemini-3.5-flash-lite"), \
                patch.object(routing,"throttle",routing.Throttle()), \
                patch("routing.fetch",side_effect=error) as send, \
                patch("swarm.leader",return_value='{"sample.py":"x=1"}') as flash:
            diff,note = workers.worker(swarm.git("rev-parse","HEAD"),dict(tasks=[],goal="demo"),task,self.args)
            send.assert_called_once()
            flash.assert_called_once()
            self.assertIn("gemini-flash-lite",note)
            self.assertIn(b"+x=1",diff)

    def test_flash_retry_existing_file(self):
        import io
        Path("index.html").write_text("<input>")
        swarm.git("add", "index.html")
        swarm.git("commit", "-m", "fixture")
        task = dict(id=5, assignment="index.html | label", brief="label")
        self.args.flash_retry = True
        with patch.dict(os.environ, SWARM_DIRECT="1", GEMINI_MODEL="gemini-3.5-flash-lite"), \
                patch("routing.fetch", return_value=io.BytesIO(
                    b'{"choices":[{"finish_reason":"length"}]}')) as router, \
                patch("swarm.leader", return_value='{"index.html":[[1,1,"<label>Amount<input></label>"]]}') as flash:
            diff, note = workers.worker(swarm.git("rev-parse","HEAD"), dict(tasks=[],goal="demo"),
                                        task, self.args)
        router.assert_called_once()
        flash.assert_called_once()
        self.assertIn("gemini-flash-lite", note)
        self.assertIn(b"+<label>Amount", diff)

    def test_truncation_stops_before_replanning(self):
        with patch.dict(os.environ, SWARM_DIRECT="1"), \
                patch("workers.request_file", side_effect=ValueError("OpenRouter output truncated")) as send, \
                patch("recovery.redirect") as redirect, self.assertRaisesRegex(ValueError, "paused"):
            workers.execute(self.db, self.args, swarm)
        self.assertEqual(send.call_count, 4)
        redirect.assert_not_called()

    def test_no_edit_requires_evidence(self):
        for name in ("a.py","b.py"):
            Path(name).write_text("x=1")
        swarm.git("add", "a.py", "b.py")
        swarm.git("commit", "-m", "fixture")
        base = swarm.git("rev-parse","HEAD")
        with patch("workers.worker", side_effect=ValueError("No changes returned")), \
                patch("swarm.leader", side_effect=['{"tasks":["a.py | x"]}', '{"tasks":["b.py | x"]}',
                    '{"approved":true,"feedback":"x=1"}', '{"approved":true,"feedback":"x=1"}']):
            workers.execute(self.db, self.args, swarm)
        self.assertEqual(base, swarm.git("rev-parse","HEAD"))
        self.assertIsNone(swarm.pending(swarm.memory(self.db, 1)))

    def test_fast_mode_bypasses_router_and_aider(self):
        import json
        self.args.fast = True
        def fake(prompt, **kwargs):
            if kwargs.get("stage") == "Flash worker":
                name = json.loads(prompt.splitlines()[-1])["target"]
                return json.dumps({name:"x = 2"})
            return '{"tasks":["a.py | make x"]}' if '"your_team": 1' in prompt else '{"tasks":["b.py | make x"]}'
        with patch.dict(os.environ, GEMINI_MODEL="gemini-3.5-flash-lite", OPENROUTER_API_KEY=""), \
                patch("swarm.leader", side_effect=fake), patch("workers.edit") as aider, \
                patch("workers.shutil.which",return_value=None):
            workers.execute(self.db, self.args, swarm)
            aider.assert_not_called()
        for t in swarm.memory(self.db,1)["tasks"]:
            self.assertIn("gemini-flash-lite attempt 1", t["report"])

    def test_excerpt(self):
        result = workers.excerpt(("irrelevant data\n"*500)+"function updateBalance() {}", "fix updateBalance")
        self.assertIn("updateBalance", result)
        self.assertLessEqual(len(result), 1600)

    def test_final_timeout_resumes_without_work_or_replanning(self):
        import subprocess
        import swarm_metrics as metrics
        with patch("workers.edit",side_effect=lambda r,p,*a:(r/p[0]).write_text("x=1")), \
                patch("quality.final",side_effect=subprocess.TimeoutExpired("codex",1.33)), \
                self.assertRaisesRegex(metrics.LimitReached,"Final review timed out"):
            workers.execute(self.db,self.args,swarm)
        head = swarm.git("rev-parse","HEAD")
        state = swarm.memory(self.db,1)
        self.assertIsNone(swarm.pending(state))
        self.assertFalse(state["verdict"])
        self.args.action,self.args.mission = "resume",1
        with patch("workers.worker",side_effect=AssertionError("unexpected edit")), \
                patch("swarm.plan",side_effect=AssertionError("unexpected plan")):
            workers.execute(self.db,self.args,swarm)
        self.assertTrue(swarm.memory(self.db,1)["verdict"].startswith("APPROVED "+head))
