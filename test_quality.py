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
                let items=JSON.parse(localStorage.items||"[]");
                function render(){
                  out.replaceChildren();
                  for (const item of items){
                    let el=document.createElement('div');el.textContent=item.name;out.append(el)
                  }
                  out.append(items.reduce((s,i)=>s+i.value,0).toFixed(2))
                }
                form.onsubmit=e=>{e.preventDefault();
                  items.push({name:form[0].value,value:+form[1].value*(form[2].selectedIndex?-1:1)});
                  localStorage.items=JSON.stringify(items);render()};render()
                </script>""")
                swarm.git("add", "index.html")
                images, errors = quality.browser_check(Path(tmp), True)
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
