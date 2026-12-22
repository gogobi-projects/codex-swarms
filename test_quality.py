import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import quality
import swarm


class Gates(unittest.TestCase):
    def test_invalid_approval(self):
        for value in ['{"approved":"true","feedback":"ok"}', '{}', 'yes']:
            with self.assertRaises(ValueError):
                quality.decision(value)

    def test_browser_veto(self):
        api = Mock()
        api.commander.return_value = '{"approved":true,"feedback":"good"}'
        with patch("quality.browser_check", return_value=([], ["overflow"])), \
                patch("quality.Path.is_file", return_value=True):
            ok, _ = quality.final(api, dict(goal="website", base="abc", tasks=[]), "syntax")
            self.assertFalse(ok)

            api.commander.assert_not_called()

    def test_mobile_clipping(self):
        import json
        import subprocess
        script = """
        const document = {documentElement:{clientWidth:390}};
        const getComputedStyle = el => el;
        const panel = {overflowX:'hidden',clientLeft:0,clientWidth:350,
          getBoundingClientRect:()=>({left:10})};
        const field = (left,parentElement=null)=>({name:'amount',visibility:'visible',
          parentElement,getBoundingClientRect:()=>({left,right:left+100,width:100,height:40})});
        const measure = """ + quality.CONTROL_BOUNDS + """;
        console.log(JSON.stringify(measure([field(20,panel),field(280,panel),field(400)])));
        """
        boxes = json.loads(subprocess.check_output(["node", "-e", script]))
        page = Mock()
        locator = page.locator.return_value.first.locator.return_value
        for i, box in enumerate(boxes):
            locator.evaluate_all.return_value = [box]
            result = quality.mobile_controls(page)
            if i:
                self.assertIn("amount", result)
            else:
                self.assertIsNone(result)

    def test_css_context(self):
        with patch("workers.read", return_value=b"input {width:100%}"), patch(
                "quality.review_decision", return_value=(True, "ok")) as review:
            quality.inspect_patch(Mock(), {}, dict(id=1, assignment="styles.css | dark"),
                                  b"+input[type=date]{color-scheme:dark}", "ok")
            self.assertIn("width:100%", review.call_args.args[1])

    def test_history_cells(self):
        row = ["Jan 10", "FoodQA", "Expense", "-$25.00"]
        quality.validate_row(row, "FoodQA", "expense", "25")
        for invalid in (row[::-1], row[:3]+["$125"], row[:2]+["Income", "$25"]):
            with self.assertRaises(ValueError):
                quality.validate_row(invalid, "FoodQA", "expense", "25")

    def test_populated_screenshots(self):
        try:
            import playwright.sync_api
        except ImportError:
            self.skipTest("Playwright optional")
        with patch("playwright.sync_api.sync_playwright") as launch, patch(
                "workers.command", return_value=b"index.html"), patch(
                "quality.mobile_controls", return_value=None), patch("quality.tracker") as tracker:
            browser = launch.return_value.__enter__.return_value.chromium.launch.return_value
            contexts = [Mock(), Mock()]
            browser.new_context.side_effect = contexts
            pages = [c.new_page.return_value for c in contexts]
            events = []
            tracker.side_effect = lambda page: events.append(("populate", page))
            for page in pages:
                page.evaluate.return_value = False
                page.screenshot.side_effect = lambda p=page, **kw: events.append(("shot", p, kw["full_page"]))
            images, errors = quality.browser_check(Path("."), True)
            self.assertEqual(errors, [])
            self.assertEqual([c.kwargs["viewport"]["width"] for c in browser.new_context.call_args_list],
                             [1440, 390])
            self.assertEqual([c.args[0]["width"] for c in pages[1].set_viewport_size.call_args_list],
                             [391, 430])
            self.assertEqual(events, [("populate", pages[0]), ("shot", pages[0], True),
                                      ("populate", pages[1]), ("shot", pages[1], True)])

    def test_layout_routing(self):
        state = dict(id=1, goal="expense tracker", tasks=[
            dict(team=team, assignment=path+" | original")
            for team, path in enumerate(("index.html", "styles.css", "app.js", "tests/test_app.js"), 1)])
        api = Mock()
        for feedback in (
                "At 390px the history panel clips the Amount heading. In index.html, "
                "#transaction-list is the tbody, so the table-layout rule targets the wrong element.",
                "At 390px, the history panel clips the Amount heading and the $100.00 income value. "
                "Extend the stacked layout to phone widths. On desktop, align the history headers.",
                "History layout at 391px: clipped Amount value"):
            rows = quality.revisions(api, state, feedback)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0][1], 2)
            self.assertTrue(rows[0][3].startswith("styles.css | "))
            self.assertIn(feedback, rows[0][3])
        api.leader.assert_not_called()
        self.assertFalse(quality.layout_only("The grid clips. Stored rows do not persist."))
        self.assertFalse(quality.layout_only("Fix layout and app.js validation."))

    def test_history_bounds(self):
        import json
        import subprocess
        script = """
        let innerWidth = 390, limit = 350, offset = 0;
        const getComputedStyle = el => ({overflowX: el.overflow || 'visible', visibility:'visible'});
        const panel = {overflow:'hidden',clientLeft:0,get clientWidth(){return limit},
            getBoundingClientRect:()=>({left:0})};
        const cell = x => ({parentElement:panel, getClientRects:()=>[1],
            getBoundingClientRect:()=>({left:x,right:x+90}),
            textBox:()=>({left:x+4,right:x+65,width:61,height:15})});
        const row = {textContent:'SalaryQA', cells:[0,90,180,300].map(cell),
            closest:()=>({querySelectorAll:()=>[0,90,180,300+offset].map(cell)})};
        const document = {documentElement:{get clientWidth(){return innerWidth}},
            querySelectorAll:()=>[row], createRange:()=>({
            selectNodeContents(el){this.el=el}, getBoundingClientRect(){return this.el.textBox()}})};
        const inspect = """ + quality.HISTORY_LAYOUT + """;
        const clipped = inspect();
        limit=390;
        const good = inspect();
        innerWidth=1440; limit=1440; offset=15;
        console.log(JSON.stringify([clipped,good,inspect()]));
        """
        clipped, good, bad = json.loads(subprocess.check_output(["node", "-e", script]))
        self.assertIn("clipped Amount value", clipped)
        self.assertIn("clipped Amount heading", clipped)
        self.assertEqual(good, [])
        self.assertIn("misaligned header and values in column 4", bad)

    def test_storage_assignment(self):
        state = dict(id=1, goal="expense tracker website", tasks=[
            dict(team=1, assignment="styles.css | style"),
            dict(team=2, assignment="app.js | implement")])
        api = Mock()
        rows = quality.revisions(api, state, "Storage failure handling needs correction in app.js. "
                                 "Show a persistent unavailable state with a retry action. Clear isCorrupted.")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][1], 2)
        self.assertTrue(rows[0][3].startswith("app.js | " + quality.STORAGE_TASK))
        api.leader.assert_not_called()
        with patch("quality.browser_check", return_value=([], ["storage failure"])) as check, patch(
                "quality.Path.is_file", return_value=True):
            state["tasks"].append(dict(assignment=rows[0][3]))
            self.assertFalse(quality.final(api, state, "syntax")[0])
            self.assertEqual(check.call_args.args[1:], (True, True))
            api.commander.assert_not_called()

    def test_storage_injection(self):
        import subprocess
        script = """
        const ledger = {items:'existing'};
        const window = {localStorage:ledger};
        """ + quality.DENY_STORAGE + """
        try { window.localStorage; throw Error('read allowed') }
        catch(e) { if(e.name !== 'SecurityError') throw e }
        if(window.__swarmRestore()!==1 || window.localStorage!==ledger) throw Error('lost data')
        """
        subprocess.run(["node", "-e", script], check=True)

    def test_recovery_sequence(self):
        context, page = Mock(), Mock()
        blocked = context.new_page.return_value
        body = blocked.locator.return_value.inner_text
        for msg in ["Storage unavailable $0.00", "Storage unavailable No transactions yet", ""]:
            body.return_value = msg
            with self.assertRaises(ValueError):
                quality.storage_recovery(context, page)
        body.return_value = "Storage unavailable. Retry"
        blocked.evaluate.return_value = 1
        with patch("quality.check_history") as verify, patch("quality.add_transaction") as add:
            quality.storage_recovery(context, page)
            self.assertEqual(verify.call_args_list[0].args, (blocked,))
            verify.assert_called_with(page, recovered=True)
            blocked.get_by_role.return_value.first.click.assert_called_once()
            add.assert_called_once_with(blocked, "income", "RecoveryQA", "10")
            page.reload.assert_called_once()

    def test_recovery_balance(self):
        page = Mock()
        page.locator.return_value.count.return_value = 0
        page.locator.return_value.inner_text.return_value = "$75.00"
        with self.assertRaisesRegex(ValueError, "85"):
            quality.check_history(page, recovered=True)
        page.locator.return_value.inner_text.return_value = "$85.00"
        quality.check_history(page, recovered=True)
        page.get_by_text.assert_any_call("RecoveryQA", exact=True)

    def test_multifile_revision(self):
        owners = {"a.py": 1, "b.py": 2}
        result = quality.group_corrections(["a.py,b.py | interface", "a.py | interface",
                                            "b.py | validation"], owners)
        self.assertEqual(result, {"a.py":"a.py | interface", "b.py":"b.py | interface\nvalidation"})
        with self.assertRaisesRegex(ValueError, "scope"):
            quality.group_corrections(["a.py | fix", "a.py,c.py | more"], owners)
        with self.assertRaisesRegex(ValueError, "three distinct"):
            quality.group_corrections(["a,b,c,d | fix"], dict.fromkeys("abcd"))

    def test_combined_storage_rejection(self):
        state = dict(id=1, goal="expense tracker", tasks=[
            dict(team=1, assignment="app.js | " + quality.STORAGE_FIX)])
        feedback = ("Three functional blockers in app.js. (1) storage retry isCorrupted "
                    "(2) atomic writes (3) safe cents. Provide team evidence.")
        with patch("swarm.leader", return_value='{"tasks":["app.js | retry","app.js | atomic writes",'
                   '"app.js | safe cents"]}') as lead:
            rows = quality.revisions(swarm, state, feedback)
        lead.assert_called_once()
        self.assertEqual(len(rows), 1)
        self.assertIn("safe cents", rows[0][3])
        self.assertIn("atomic writes", rows[0][3])
        self.assertIn(feedback, rows[0][2])

    def test_scope(self):
        with patch("swarm.leader", return_value='{"tasks":["unrelated.js | edit"]}'), \
                self.assertRaisesRegex(ValueError, "scope"):
            quality.revisions(swarm, dict(id=1, goal="site", tasks=[
                dict(assignment="index.html | site", team=1)]), "fix")

    @unittest.skipUnless(os.getenv("SWARM_BROWSER_TEST"), "optional Chromium integration")
    def test_browser(self):
        with tempfile.TemporaryDirectory() as tmp:
            cwd = os.getcwd()
            try:
                os.chdir(tmp)
                swarm.git("init")
                Path("index.html").write_text("""<!doctype html><form>
                <input type=text><input type=number><select><option>Income</option>
                <option>Expense</option></select><button>Add</button></form><section></section>
                <script>
                const form=document.querySelector("form"), out=document.querySelector("section");
                let items;
                function load(){
                  try { items=JSON.parse(localStorage.items||"[]"); }
                  catch(e){
                    form.hidden=true;
                    out.innerHTML='Storage unavailable <button>Retry</button>';
                    out.querySelector('button').onclick=load;
                    return;
                  }
                  form.hidden=false;render();
                }
                function render(){
                  out.replaceChildren();
                  for (const item of items){
                    let el=document.createElement('div');el.textContent=item.name;out.append(el)
                  }
                  out.append(items.reduce((s,i)=>s+i.value,0).toFixed(2))
                }
                form.onsubmit=e=>{e.preventDefault();
                  items.push({name:form[0].value,value:+form[1].value*(form[2].selectedIndex?-1:1)});
                  localStorage.items=JSON.stringify(items);render()};load()
                </script>""")
                swarm.git("add", "index.html")
                images, errors = quality.browser_check(Path(tmp), True, recovery=True)
                self.assertEqual(errors, [])
                self.assertEqual(len(images), 2)
                self.assertTrue(all(p.stat().st_size for p in images))
            finally:
                os.chdir(cwd)

    def test_legacy_rescope(self):
        import sqlite3
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        swarm.initialize(db)
        with db:
            db.execute("INSERT INTO missions VALUES(1,'website','base','REJECTED abc global defects')")
            for name in ("index.html", "app.js", "styles.css"):
                db.execute("INSERT INTO tasks VALUES(NULL,1,1,'first',?,'done')", (name+" | build",))
            db.execute("INSERT INTO tasks VALUES(5,1,1,'global defects','index.html | everything',NULL)")
        state = swarm.memory(db, 1)
        reply = '{"tasks":["index.html | labels","app.js | row order","styles.css | spacing"]}'
        with patch("swarm.leader", return_value=reply) as lead:
            new = quality.migrate_pending(swarm, db, state, "abc")
            self.assertEqual(new["tasks"][:3], state["tasks"][:3])
            self.assertEqual(new["tasks"][3]["id"], 5)
            self.assertEqual(len(new["tasks"]), 6)
            self.assertNotIn("global defects", new["tasks"][3]["brief"])
            quality.migrate_pending(swarm, db, new, "abc")
            lead.assert_called_once()

    def test_local_review(self):
        task = dict(id=5, assignment="index.html | labels", brief="global layout")
        api = Mock()
        api.leader.return_value = '{"approved":true,"feedback":"labels present"}'
        self.assertTrue(quality.inspect_patch(api, {}, task, b"+<label>Name</label>", "ok")[0])
        self.assertNotIn("global layout", api.leader.call_args.args[0])
        self.assertFalse(quality.inspect_patch(api, {}, task, br"+</label>\n<input>", "ok")[0])

    def test_review_only_retry(self):
        api = Mock()
        api.leader.side_effect = ['{"approved":"yes"}','{"approved":true,"feedback":"correct"}']
        self.assertTrue(quality.review_decision(api,"diff")[0])
        self.assertEqual(api.leader.call_count, 2)
        self.assertTrue(api.leader.call_args.kwargs["review"])
        self.assertIn("diff",api.leader.call_args.args[0])

    def test_bad_reviews_never_approve(self):
        api = Mock()
        api.leader.return_value = '{}'
        with self.assertRaisesRegex(ValueError,"Approval withheld"):
            quality.review_decision(api,"diff")
        self.assertEqual(api.leader.call_count, 2)

    def test_usage_log(self):
        import json
        import swarm_metrics as metrics
        with tempfile.TemporaryDirectory() as tmp, patch.object(metrics,"_path",None):
            metrics.start(Path(tmp))
            with metrics.measure("OpenRouter worker") as row:
                metrics.router(row, {"choices":["private"],"usage":{"completion_tokens":8192,
                    "completion_tokens_details":{"reasoning_tokens":7989}}})
            with metrics.measure("Gemini review") as row:
                metrics.gemini(row, {"usageMetadata":{"promptTokenCount":99,"thoughtsTokenCount":10}})
            raw = metrics._path.read_text()
            self.assertNotIn("private",raw)
            first, second = map(json.loads,raw.splitlines())
            self.assertEqual(first["reasoning"],7989)
            self.assertEqual(second["input"],99)
