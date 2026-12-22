import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
import urllib.request

import quality
import routing
import workers
import swarm_metrics as metrics


class RoutingTests(unittest.TestCase):
    def test_available_models(self):
        base = dict(context_length=65536, pricing=dict(prompt="0",completion="0"),
                    architecture=dict(input_modalities=["text"],output_modalities=["text"]))
        data = [dict(base,id="vendor/code:free"),dict(base,id="vendor/code"),
                dict(base,id="vendor/paid:free",pricing=dict(prompt="0",completion="1")),
                dict(base,id="vendor/small:free",context_length=4000)]
        self.assertEqual(routing.candidates(data), ["vendor/code:free", routing.FREE])

    def test_pool_learns_per_extension_across_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"routing.sqlite"
            names = ["v/a:free", "v/b:free", routing.FREE]
            pool = routing.Pool(names,path)
            first = pool.pick(".js")
            self.assertNotEqual(pool.pick(".js",first), first)
            for model, kind, seconds in [(names[0],".js",4),(names[1],".js",15),
                                         (names[0],".css",18),(names[1],".css",3)]:
                pool.record(model, kind, seconds, True)
            pool = routing.Pool(names,path)
            self.assertEqual(pool.pick(".js"),names[0])
            self.assertEqual(pool.pick(".css"),names[1])
            pool.record(names[0],".js",60,False)
            self.assertNotEqual(pool.pick(".js"),names[0])

    def test_child_round_trip_without_network(self):
        req = urllib.request.Request("data:application/json,%7B%22test%22%3A1%7D")
        with routing.fetch(req) as out:
            self.assertEqual(json.load(out), {"test":1})

    def test_stalled_process_is_killed(self):
        # Run a real Python child that continuously produces bytes, without a network.
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp)/"stall.py"
            script.write_text("import time\nfor i in range(500):\n print('tick',flush=True)\n time.sleep(0.01)\n")
            start = time.monotonic()
            with patch.object(routing,"__file__",str(script)), patch.object(routing,"SECONDS",0.25):
                with routing.attempt("slow worker"), self.assertRaises(routing.Deadline):
                    routing.fetch(urllib.request.Request("https://invalid.invalid/"))
            self.assertLess(time.monotonic()-start,2)

    def test_deadline_shared_by_all_files_in_attempt(self):
        with patch.object(routing,"monotonic",side_effect=[0,0,25,61]):
            with routing.attempt("test"):
                self.assertEqual(routing.remaining(),35)
                with self.assertRaises(routing.Deadline):
                    routing.remaining()

    def test_budget_wins_over_attempt_deadline(self):
        with patch.object(metrics,"budget",metrics.Budget(4096,1,2)), routing.attempt("test"):
            self.assertLessEqual(routing.remaining(),1)
            metrics.budget.deadline=0
            with self.assertRaises(metrics.LimitReached):
                routing.remaining()

    def test_batch_html_css_for_one_team(self):
        api=Mock()
        state=dict(id=1,goal="scoreboard",tasks=[
            dict(team=1,assignment="index.html,styles.css | scoreboard")])
        rows=quality.revisions(api,state,"desktop layout: controls gap is 12px. In index.html "
                "give each section aria-labelledby and replace score divs with <output>.")
        api.leader.assert_not_called()
        tasks=[dict(team=t,id=i,assignment=a,brief=b,report=None)
               for i,(_,t,b,a) in enumerate(rows)]
        batch=workers.batch(dict(tasks=tasks),2)
        self.assertEqual({workers.targets(t)[0] for t in batch},{"index.html","styles.css"})
        self.assertEqual(len(workers.batch(dict(tasks=tasks),1)),1)
        for task in tasks:
            task["brief"]="normal"
        self.assertEqual(len(workers.batch(dict(tasks=tasks),2)),1)

    def test_fallback_if_catalog_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp, patch("routing.Path.home",return_value=Path(tmp)), \
                patch("routing.fetch",side_effect=OSError):
            self.assertEqual(routing.discover().models,[routing.FREE])

    def test_progress(self):
        with patch("builtins.print") as log:
            with routing.progress("Task 8",interval=0.01):
                time.sleep(0.06)
            self.assertIn("Task 8 still working",log.call_args.args[0])
