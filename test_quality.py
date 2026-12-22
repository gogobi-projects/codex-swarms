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
