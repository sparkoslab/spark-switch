import os
import stat
import sys
import unittest

from spark_switch import config, safe

from .helpers import ROOT, Case

M = {"name": "Desk", "url": "http://192.168.1.50:11434", "kind": "ollama"}


class Settings(Case):
    def test_the_example_is_valid_and_survives_saving(self):
        c = config.check(config.parse((ROOT / "switch.example.yaml").read_text(encoding="utf-8")))
        self.assertEqual(([m["name"] for m in c["machines"]], [p["name"] for p in c["profiles"]], c["active"]), (["This computer", "Closet"], ["Everyday", "Already running", "Big one"], "Everyday"))
        self.assertEqual((c["profiles"][2]["also"], c["profiles"][2]["start"][0]), (["Closet"], "llama-server"))
        f = self.folder() / "switch.yaml"
        config.save(f, c)
        self.assertEqual(config.read(f), c)
        config.save(f, {**c, "active": None})
        self.assertIsNone(config.read(f)["active"])
        self.assertIn('active: "Everyday"', f.with_name("switch.yaml.bak").read_text())
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(f.stat().st_mode), 0o600)

    def test_strange_text_survives(self):
        c = config.check({"machines": [M], "profiles": [{"name": 'yes: "no" #1', "machine": "Desk", "model": "a:b", "start": ["x", "", "a\nb", "- c", "'", "\u2028é😀"]}]})
        self.assertEqual(config.check(config.parse(config.dump(c))), c)

    def test_a_model_name_can_be_long(self):
        name = "/models/" + "long/" * 40
        self.assertEqual(config.check({"machines": [M], "profiles": [{"name": "A", "machine": "Desk", "model": name}]})["profiles"][0]["model"], name)

    def test_nothing_yet(self):
        self.assertEqual(config.read(self.folder() / "switch.yaml"), {"machines": [], "profiles": [], "active": None})

    def test_mistakes_are_said(self):
        P = {"name": "A", "machine": "Desk", "model": "a"}
        for c, says in (({"machines": [M, {**M, "name": "desk"}]}, "already a machine"), ({"machines": [{**M, "url": "192.168.1.50"}]}, "needs an address like"), ({"machines": [{**M, "kind": "magic"}]}, "kind is ollama"),
                        ({"machines": [{"name": "x"}]}, "machines, entry 1: has name, url"), ({"machines": [{**M, "color": "red"}]}, "entry 1"), ({"machines": "Desk"}, "should be a list"), ({"machines": [{**M, "name": ""}]}, "needs a name"),
                        ({"machines": [{**M, "key": "a\nb"}]}, "one line"), ({"machines": [M], "profiles": [{**P, "machine": "Attic"}]}, "names from the list"), ({"machines": [M], "profiles": [{**P, "also": ["Attic"]}]}, "names from the list"),
                        ({"machines": [M], "profiles": [{"name": "A", "machine": "Desk"}]}, "Ollama needs to know which model"), ({"machines": [M], "profiles": [{**P, "name": "Spark"}]}, "always means the active model"),
                        ({"machines": [M], "profiles": [P, P]}, "already a profile"), ({"machines": [M], "profiles": [{**P, "start": "docker start x"}]}, "should be a list"), ({"machines": [M], "profiles": [P], "active": "B"}, "no profile called B"), ({"servers": []}, "should look like"), ([], "should look like")):
            with self.subTest(says=says), self.assertRaisesRegex(config.ConfigError, says):
                config.check(c)

    def test_broken_yaml_names_the_line(self):
        for text, line in (("machines:\n\t- name: x", 2), ("a: 1\na: 2", 2), ("a: 'x", 1), ("a:\n  - 1\n b: 2", 3), ("just words", 1), ("a: &x 1", 1)):
            with self.subTest(text=text), self.assertRaisesRegex(config.ConfigError, "line %d" % line):
                config.parse(text)

    def test_v1_at_the_end_is_fine(self):
        self.assertEqual(config.address("http://localhost:8000/v1/", "x"), "http://localhost:8000")

    @unittest.skipIf(sys.platform == "win32", "Windows has no such file modes")
    def test_a_file_others_can_change_is_refused(self):
        f = self.folder() / "switch.yaml"
        config.save(f, config.check({}))
        os.chmod(f, 0o666)
        with self.assertRaisesRegex(config.ConfigError, "chmod 600"):
            config.read(f)


class OnlyHome(unittest.TestCase):
    def test_addresses(self):
        for a, home in (("127.0.0.1", True), ("192.168.1.50", True), ("::1", True), ("fe80::1%en0", True), ("8.8.8.8", False), ("0.0.0.0", False), ("::ffff:8.8.8.8", False), ("2606:4700:4700::1111", False)):          # privacy-gate: ok public DNS services everybody knows, to be refused
            self.assertIs(safe.is_local(a), home, a)

    def test_the_internet_is_refused_before_anything_is_sent(self):
        with self.assertRaisesRegex(safe.NotLocal, "not on your home network"):
            safe.connection("http://8.8.8.8:80")             # privacy-gate: ok a public DNS service everybody knows, to be refused

    def test_odd_addresses(self):
        for u in ("", None, "localhost:1", "ftp://localhost", "http://", "http://user:x@localhost", "http://localhost:99999", "http://localhost/?a=1", "http://local host", "http://localhost\r\nX: y", "file:///etc/passwd"):
            with self.subTest(u=u), self.assertRaises(safe.NoAnswer):
                safe.connection(u)


if __name__ == "__main__":
    unittest.main()
