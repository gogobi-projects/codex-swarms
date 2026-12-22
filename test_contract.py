import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import acceptance
import benchmark
import quality
import swarm
from test_blueprint import fixture
import swarm_metrics as metrics
import workers


class ContractTests(unittest.TestCase):
    def test_parallel_reservations_and_unknown_usage(self):
        b = metrics.Budget(1000, 30, 5)
        with b.reserve(800) as first:
            with b.reserve(800) as other:
                self.assertEqual(other["cap"], 200)
                with self.assertRaises(metrics.LimitReached):
                    with b.reserve(300):
                        self.fail("overbooked")
            first["used"] = 50
        self.assertEqual(b.remaining, 750)
        b.deadline = 0
        with self.assertRaises(metrics.LimitReached):
            b.timeout(10)

    def test_call_and_output_limits(self):
        result = {"candidates":[{"content":{"parts":[{"text":"ok"}]}}],
                  "usageMetadata":{"promptTokenCount":20,"totalTokenCount":45}}
        b = metrics.Budget(500, 10, 1)
        with patch.object(metrics, "budget", b), patch.dict(os.environ, GEMINI_API_KEY="fake",
                GEMINI_MODEL="gemini-3.5-flash-lite"), patch("urllib.request.urlopen",
                return_value=io.BytesIO(json.dumps(result).encode())) as send:
            swarm.leader("sample")
            self.assertEqual(json.loads(send.call_args.args[0].data)["generationConfig"]["maxOutputTokens"],500)
            self.assertEqual(b.remaining,475)
            with self.assertRaises(metrics.LimitReached):
                swarm.leader("second")
            send.assert_called_once()

    def test_free_worker_limit(self):
        response = {"choices":[{"message":{"content":'{"a.js":"ok"}'}}],
                    "usage":{"prompt_tokens":500,"total_tokens":520}}
        with patch.object(metrics,"budget",metrics.Budget(300,10,1)), patch.dict(os.environ,
                OPENROUTER_API_KEY="fake"), patch("routing.fetch",
                return_value=io.BytesIO(json.dumps(response).encode())) as send:
            workers.request_file("a.js", {"a.js":""}, "edit", ("openrouter/openrouter/free","OPENROUTER_API_KEY"))
            self.assertEqual(json.loads(send.call_args.args[0].data)["max_tokens"], 300)
            self.assertEqual(json.loads(send.call_args.args[0].data)["reasoning"]["max_tokens"], 512)
            self.assertEqual(metrics.budget.remaining,280)

    def test_bad_contract_and_ownership(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/"requirements.json"
            for steps in [[["exec","anything"]],[["click","#only"]],[["text","body","ok"]]]:
                p.write_text(json.dumps({"criteria":["check"],"steps":steps}))
                with self.assertRaises(ValueError):
                    acceptance.load(p)
        with self.assertRaisesRegex(ValueError,"share"):
            acceptance.validate_teams({"teams":2}, ["a","b"], [(1,"a","x.js | x"),(2,"b","X.js | y")])

    def test_failure_names_step(self):
        page = Mock()
        page.wait_for_function.side_effect = TimeoutError()
        with self.assertRaisesRegex(ValueError, "step 2 failed.*score"):
            acceptance.exercise(page, [["click","#add"],["text","#score","1"]])

    def test_contract_persists_while_assignments_change(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        swarm.initialize(db)
        spec = dict(criteria=["save after edit"])
        with patch("swarm.commander",return_value=fixture((("app.js",),),["original brief"])), patch(
                "swarm.leader",return_value='{"tasks":["app.js | save"]}'):
            mid = swarm.plan(db,"demo","base",spec)
        spec["criteria"].clear()
        db.execute("UPDATE tasks SET brief='retry'")
        contract = swarm.memory(db,mid)["contract"]
        self.assertEqual(contract["criteria"], ["save after edit"])
        self.assertEqual(contract["briefs"], ["original brief"])
        self.assertEqual(contract["blueprint"]["files"][0]["path"], "app.js")

    def test_benchmark_flow_offline(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir,os.getcwd())
        os.chdir(tmp.name)
        swarm.git("init","-b","main")
        swarm.git("config","user.name","test")
        swarm.git("config","user.email","test@example.invalid")
        swarm.git("commit","--allow-empty","-m","base")
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        swarm.initialize(db)
        args = SimpleNamespace(action="run",goal=benchmark.GOAL,spec=benchmark.SPEC,
                               jobs=2,test="syntax",rounds=1,groq_free=False)
        verdict = '{"approved":true,"feedback":"fixture"}'
        def lead(prompt, **kwargs):
            if kwargs.get("review"):
                return verdict
            if "Turn the rejection" in prompt:
                return '{"tasks":["app.js | fix counter"]}'
            if '"your_team": 1' in prompt:
                return '{"tasks":["index.html,styles.css | interface"]}'
            return '{"tasks":["app.js | counters"]}'
        def edit(name, files, prompt, route, **kwargs):
            self.assertIn("#home-plus",prompt)
            if name=="app.js":
                return {name:[["let score=1;","let score=0;"]]} if files[name] else {name:"let score=1;"}
            return {name:"<p>fixture</p>" if name=="index.html" else "body {color:black}"}
        def browser(folder,expense,recovery,steps,layout):
            self.assertEqual(layout, benchmark.SPEC["layout"])
            self.assertEqual(steps,benchmark.SPEC["steps"])
            if "score=1" in Path("app.js").read_text():
                return [],["Acceptance step 1 failed"]
            return [1,2],[]
        with patch.dict(os.environ, SWARM_DIRECT="1",OPENROUTER_API_KEY="offline",
                GEMINI_API_KEY="offline",GEMINI_MODEL="fake"), patch("swarm.leader",side_effect=lead), patch(
                "swarm.commander",side_effect=[fixture((("index.html","styles.css"),("app.js",))), verdict,
                json.dumps(dict(approved=True,feedback="ok",visual=dict(desktop=json.loads(verdict),
                mobile=json.loads(verdict))))]) as codex, patch(
                "workers.request_file",side_effect=edit), patch("quality.browser_check",side_effect=browser) as check:
            workers.execute(db,args,swarm)
        records = db.execute("SELECT outcome,timing FROM performance ORDER BY seq").fetchall()
        self.assertEqual([r[0] for r in records], ["approved"] * 3)
        self.assertIn("seconds",json.loads(records[0][1]))
        self.assertEqual(check.call_count,2)
        self.assertEqual(codex.call_count,3)
        self.assertIn("frozen_acceptance",codex.call_args.args[0])
        self.assertTrue(swarm.memory(db,1)["verdict"].startswith("APPROVED"))
        self.assertEqual(swarm.git("rev-list","--count","main..HEAD"),"3")
        self.assertEqual(swarm.git("status","--porcelain"),"")

    def test_short_review_budget_does_not_dispatch_codex(self):
        api = Mock()
        with patch.object(metrics,"budget",metrics.Budget(3000,1.33,5)), \
                self.assertRaisesRegex(metrics.LimitReached,"20s left"):
            quality.final(api,dict(goal="demo",base="abc",tasks=[]),"ok")
        api.commander.assert_not_called()

    def test_mixed_review_keeps_storage_correction(self):
        api = Mock()
        state = dict(id=1,goal="scoreboard",tasks=[
            dict(team=1,assignment="index.html,styles.css | scoreboard"),
            dict(team=2,assignment="app.js | controller")])
        feedback = ("Center controls with an 8px gap. Storing a negative score and reloading "
                    "keeps the other score. Validate both fields as nonnegative safe integers "
                    "and discard the entire saved pair if either fails. "
                    "Give each display role=status and aria-live=polite.")
        rows = quality.revisions(api,state,feedback)
        self.assertEqual({row[3].split(" | ")[0]:row[1] for row in rows},
                         {"styles.css":1,"index.html":1,"app.js":2})
        api.leader.assert_not_called()
