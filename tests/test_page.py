"""The real page in a hidden browser. Needs `pip install playwright` and `playwright install chromium`; skipped without them."""
import unittest
import unittest.mock

from spark_switch import config, demo
from spark_switch.cluster import Cluster

from .helpers import GB, Case, wait
from .recorded import Engine

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sync_playwright, "playwright is not installed")
class Page(Case):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(args=["--mute-audio"])

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, c, size=(1280, 900), key=None, names=(), host="localhost", hash=""):
        self.start(c, key, names)
        self.url, self.bad, self.quiet = "http://%s:%d" % (host, self.port), [], ()
        ctx = self.browser.new_context(viewport={"width": size[0], "height": size[1]}, has_touch=size[0] < 900, is_mobile=size[0] < 900)
        self.addCleanup(ctx.close)
        p = self.p = ctx.new_page()
        p.set_default_timeout(10000)
        p.on("pageerror", lambda e: self.bad.append(str(e)))
        p.on("console", lambda m: self.bad.append(m.text) if m.type == "error" and not any(q in m.text for q in self.quiet) else None)
        p.on("request", lambda r: self.bad.append("OUTSIDE " + r.url) if r.url.startswith("http") and not r.url.startswith(self.url) else None)
        self.addCleanup(lambda: self.assertEqual(self.bad, []))
        p.goto(self.url + hash)
        return p

    def demo(self, **kw):
        settings, machines = demo.build()
        for m in machines:
            m.speed = .3
            self.addCleanup(m.srv.server_close)
            self.addCleanup(m.srv.shutdown)
        self.c = Cluster(None, settings)
        self.addCleanup(self.c.close)
        p = self.open(self.c, **kw)
        p.wait_for_selector(".meter")
        return p

    def test_the_demo_at_a_glance(self):
        p = self.demo()
        wait(lambda: p.locator(".meter").count() == 6)
        self.assertEqual((p.inner_text("#big"), p.inner_text("#mode"), p.inner_text("#sum")), ("Everyday", "Demo, made up", "2 of 2 machines on, 0 answers"))
        self.assertEqual(p.locator("#profiles button[aria-pressed=true]").inner_text().split("\n")[0], "Everyday")
        self.assertIn("of 32 GB", p.locator(".machine").first.inner_text())
        self.assertEqual(p.locator("#facts code").all_inner_texts(), [self.url + "/v1", "spark"])

    def test_switch_and_ask(self):
        p = self.demo()
        p.click("[data-profile=Coding]")
        p.get_by_text("Changing to").wait_for()
        p.fill("#say", "Hello")
        p.click("#try button")                               # asked while it loads: the new one answers
        p.wait_for_selector("#by:not(:empty)")
        self.assertRegex(p.inner_text("#by"), r"^coder:30b on Desk, [\d.]+ s, made up$")
        self.assertIn("no model is running", p.inner_text("#answer"))
        wait(lambda: p.locator("[data-profile=Coding][aria-pressed=true]").count() == 1)
        self.assertEqual((p.inner_text("#over"), p.inner_text("#big")), ("Your apps talk to", "Coding"))

    def test_stop(self):
        p = self.demo()
        p.click("[data-profile='Deep thinking']")
        p.click("[data-do=cancel]")
        wait(lambda: self.c.job is None)
        wait(lambda: p.inner_text("#over") == "Your apps talk to")
        self.assertEqual((p.inner_text("#big"), p.is_visible("#trouble")), ("Everyday", False))

    def test_first_run(self):
        m = self.machine("X", {"llama:8b": GB, "tiny:1b": GB}, ["llama:8b"])
        folder = self.folder()
        c = Cluster(folder)
        self.addCleanup(c.close)
        c.find = lambda url=None, real=c.find: real(url or m.url)          # not the engines this computer may really have
        p = self.open(c)
        p.wait_for_selector("#setup[open] [data-p]")
        self.assertEqual((p.input_value("[data-m='0']"), p.locator("#ps li").count()), ("This computer", 2))
        p.fill("[data-m='0']", "Desk")
        p.fill("[data-p='0']", "Everyday")
        p.fill("[data-p='1']", "Quick")
        self.assertEqual(p.get_attribute("[data-on='1']", "aria-checked"), "true")
        p.click("#save")
        p.get_by_text("Pick a model below.").wait_for()
        p.click("[data-profile=Quick]")
        wait(lambda: p.locator("[data-profile=Quick][aria-pressed=true]").count() == 1)
        got = config.read(folder / "switch.yaml")
        self.assertEqual((got["active"], got["machines"][0]["name"], got["machines"][0]["stats"], [x["model"] for x in got["profiles"]]), ("Quick", "Desk", "here", ["llama:8b", "tiny:1b"]))

    def test_setup_says_what_is_wrong(self):
        p = self.demo()
        self.quiet = ("502", "400")
        p.click("#gear")
        p.fill("#url", "example.com")
        p.route("**/api/find", lambda r: r.fulfill(status=502, json={"error": "example.com is not on your home network, so Spark Switch won't talk to it"}))          # the real refusal is in test_config; here nothing looks up a name
        p.click("#addm button")
        p.get_by_text("is not on your home network").wait_for()
        p.fill("[data-p='0']", "Coding")
        p.click("#save")
        p.get_by_text('There is already a profile called "Coding"').wait_for()
        p.click("[data-close]")
        self.assertEqual(self.c.active, "Everyday")

    def test_the_first_minutes_with_ollama(self):
        e, c = Engine(self, "ollama thinking"), self.cluster(None, self.folder())
        c.find = lambda url=None: [{"url": e.url, "kind": "ollama", "models": c.models(e.url, "ollama")["models"]}]
        watch, c.watch = c.watch, lambda: None               # nobody has looked at the machine yet
        p = self.open(c)
        p.wait_for_selector("#ps li")
        self.assertEqual(p.locator("#ps [aria-checked=true]").count(), 3)            # everything it found is ready to switch between, not only the first
        p.click("#save")
        p.wait_for_selector("#profiles button")
        self.assertEqual(p.locator("#profiles .pill").all_inner_texts(), ["Switch to it"] * 3)          # it said "Not there" about models that were there
        c.watch = watch
        c.watch()
        p.click("[data-profile='qwen3:0.6b']")
        p.wait_for_selector("[data-profile='qwen3:0.6b'] .pill.live")

    def test_names_are_only_text(self):
        m = self.machine("X", {"<img src=x onerror=alert(1)>": GB})
        self.c = self.cluster({"machines": [{"name": "<b>Desk</b>", "url": m.url, "kind": "ollama"}], "profiles": [{"name": '"><script>', "machine": "<b>Desk</b>", "model": "<img src=x onerror=alert(1)>"}]})
        p = self.open(self.c)
        p.wait_for_selector(".machine")
        p.click("#gear")
        p.wait_for_selector("#ps li")
        self.assertEqual(p.locator("main b b, main img, main script, #setup img, #setup li b").count(), 0)

    def test_another_device(self):
        with unittest.mock.patch.object(type(self), "browser", self.pw.chromium.launch(args=["--mute-audio", "--host-resolver-rules=MAP box.example.com 127.0.0.1"])):
            self.addCleanup(self.browser.close)
            c = self.pair()
            p = self.open(c, key="k" * 40, names=["box.example.com"], host="box.example.com", hash="/#" + "k" * 40)
            p.wait_for_selector(".meter")
            self.assertEqual((p.url, p.is_visible("#gear"), p.locator("#facts code").first.inner_text()), (self.url + "/", False, self.url + "/v1"))
            p.click("[data-profile=B]")
            wait(lambda: c.active == "B")
            p.context.clear_cookies()
            self.quiet = ("401",)
            p.get_by_text("This device needs the link").wait_for()

    def test_a_phone_sized_screen(self):
        p = self.demo(size=(360, 740))
        self.assertLessEqual(p.evaluate("document.documentElement.scrollWidth"), 360)
        p.click("#gear")
        p.wait_for_selector("#setup[open]")
        self.assertLessEqual(p.evaluate("document.querySelector('#setup').scrollWidth - document.querySelector('#setup').clientWidth"), 0)
        small = p.evaluate("[...document.querySelectorAll('button')].filter(b => b.offsetParent && b.getBoundingClientRect().height < 30).map(b => b.className + b.textContent)")
        self.assertEqual(small, [])

    def test_the_focus_stays_when_the_page_updates(self):
        p = self.demo()
        p.focus("[data-profile=Coding]")
        self.c.switch("Small and quick")
        wait(lambda: p.inner_text("#big") == "Small and quick" and p.inner_text("#over") == "Your apps talk to")
        self.assertEqual(p.evaluate("document.activeElement.dataset.profile"), "Coding")

    def test_the_server_goes_away_and_comes_back(self):
        p = self.demo()
        self.quiet = ("ERR_FAILED",)
        p.route("**/api/state", lambda r: r.abort())
        p.wait_for_selector("#lost:not([hidden])")
        p.unroute("**/api/state")
        p.wait_for_selector("#lost", state="hidden")


if __name__ == "__main__":
    unittest.main()
