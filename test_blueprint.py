import json
import unittest
from unittest.mock import Mock

import acceptance
import benchmark
import blueprint
import quality


def fixture(groups=(("a.py",), ("b.py",)), teams=None):
    return json.dumps(dict(teams=teams or [f"Build team {i}" for i in range(len(groups))],
        files=[dict(team=i, path=p, purpose="Implement "+p) for i,group in enumerate(groups,1) for p in group],
        architecture="Static components", interfaces=["#home-plus increments #home"],
        decisions=["Local state for offline use"],checks=["Retain values after reload"],
        design=dict(direction="Sports",palette="Navy and gold",type="Bold numerals",
                    layout="Center toolbar",responsive="Stack on phones",review="Check label alignment")))


class BlueprintTests(unittest.TestCase):
    def test_strict_spec(self):
        for field in ("files","architecture","interfaces","decisions","checks","design"):
            plan = json.loads(fixture((("index.html",),)))
            del plan[field]
            with self.assertRaises(ValueError):
                blueprint.decode(json.dumps(plan), {})

    def test_cross_team_or_missing_file(self):
        plan = blueprint.decode(fixture(),{})
        for assignments in [["b.py | wrong owner"], ["a.py | x","a.py | y"], []]:
            with self.assertRaises(ValueError):
                blueprint.assignments(plan,1,assignments)
        with self.assertRaises(ValueError):
            blueprint.decode(fixture(),benchmark.SPEC)

    def test_scoped_chunks(self):
        plan = blueprint.decode(fixture((("index.html","styles.css"),("app.js",))),benchmark.SPEC)
        state = dict(contract=dict(benchmark.SPEC, blueprint=plan))
        code = blueprint.context(state,dict(assignment="app.js | logic"))
        self.assertNotIn("design",code)
        self.assertNotIn("steps",code)
        self.assertEqual(code["interfaces"],plan["interfaces"])
        self.assertEqual([f["path"] for f in code["files"]],["app.js"])
        css = blueprint.context(state,dict(assignment="styles.css | style"))
        self.assertEqual(css["design"],plan["design"])
        self.assertEqual(css["layout"],benchmark.SPEC["layout"])

    def test_screenshot_geometry(self):
        page = Mock()
        el = page.locator.return_value
        el.count.return_value = 1
        el.is_visible.return_value = True
        el.bounding_box.return_value = dict(x=0,width=67,height=38)
        el.evaluate.return_value = 32
        errors = acceptance.layout_errors(page,benchmark.SPEC["layout"],1440)
        for needle in ("#reset", "off center","minimum 44px", "font 32"):
            self.assertIn(needle,errors[0])
        for width in [390,1440]:
            el.bounding_box.return_value = dict(x=width/2-30,width=60,height=48)
            el.evaluate.return_value = 72
            self.assertEqual(acceptance.layout_errors(page,benchmark.SPEC["layout"],width),[])

    def test_visual_rejection_overrides_overall_approval(self):
        approval = dict(approved=True,feedback="clear grouping")
        with self.assertRaises(ValueError):
            quality.visual_decision(json.dumps(approval))
        report = dict(approval,visual=dict(desktop=approval,mobile=dict(
            approved=False,feedback="Reset detached from panels")))
        ok, feedback = quality.visual_decision(json.dumps(report))
        self.assertFalse(ok)
        self.assertIn("Reset detached",feedback)

    def test_score_profile_includes_saved_missions(self):
        self.assertTrue(acceptance.scoreboard(benchmark.SPEC["steps"],benchmark.SPEC["layout"]))
        self.assertFalse(acceptance.scoreboard([],benchmark.SPEC["layout"]))

    def test_unequal_scores_both_sides(self):
        for width, long_score in ((390,"12345"), (1440,"12345678")):
            for defect in ("home", "away", None):
                scores = {"home":"1","away":"0"}
                page = Mock()
                def locate(selector):
                    name = selector[1:].split("-")[0]
                    el = Mock()
                    el.evaluate.side_effect = lambda script, value: scores.update({name:value})
                    shift = 64 if name == defect and scores[name] == long_score else 0
                    el.bounding_box.return_value = dict(x=10 if name=="home" else 210,
                                                       width=48, y=200+shift)
                    return el
                page.locator.side_effect = locate
                errors = acceptance.score_rows(page,width)
                if defect:
                    self.assertIn("64.0px",errors[0])
                    self.assertIn(long_score,errors[0])
                    self.assertTrue(quality.layout_only(errors[0]))
                else:
                    self.assertEqual(errors,[])
                    self.assertEqual(scores,dict(home="0",away=long_score))

    def test_stacked_scores(self):
        page = Mock()
        page.locator.return_value.bounding_box.return_value = dict(x=20,width=48,y=32)
        self.assertEqual(acceptance.score_rows(page,390),[])
        page.locator.return_value.evaluate.assert_not_called()
