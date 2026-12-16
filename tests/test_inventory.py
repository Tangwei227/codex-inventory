"""No credentials, external commands or network needed."""
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / "skills/codex-inventory"
sys.path.insert(0, str(ROOT / "scripts"))

import commands
import discover
import inventory


class InventoryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name).resolve()
        self.root = self.dir / "skills"
        self.root.mkdir()
        isolated = patch.dict(os.environ, {"HOME": str(self.dir), "PATH": str(self.dir / "bin"),
                                           "CODEX_HOME": str(self.dir / ".codex")})
        isolated.start()
        self.addCleanup(isolated.stop)

    def skill(self, folder, name, desc="Example", body=""):
        f = self.root / folder / "SKILL.md"
        f.parent.mkdir(parents=True)
        f.write_text(f"---\nname: {name}\ndescription: {desc}\n---\n{body}", encoding="utf-8")
        return f

    def manifest(self, data):
        f = self.dir / "session.json"
        f.write_text(json.dumps(data))
        return f

    def scan(self, manifest=None):
        return discover.discover([(self.root, "custom")], manifest)

    def program(self, relative):
        f = self.dir / relative
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("#!/bin/sh\nexit 99\n")
        f.chmod(0o700)
        return f

    def report(self, *args):
        out = self.dir / "out"
        with contextlib.redirect_stdout(io.StringIO()):
            inventory.main(["--root", str(self.root), "--out", str(out), "--json", *args])
        return json.loads((out / "inventory.json").read_text()), (out / "inventory.html").read_text()

    def test_complete_names_paths_and_aliases(self):
        f = self.skill("a", "same")
        g = self.skill("b", "same")
        (self.root / "alias").symlink_to(f.parent, target_is_directory=True)
        self.skill("not-loaded", "other")
        s = self.manifest([{"path": str(f), "used": True}, str(g)])
        d, _ = self.report("--session", str(s))
        self.assertEqual((d["counts"]["files"], d["counts"]["listed"], d["counts"]["listed_names"]), (3, 2, 1))
        self.assertEqual(d["counts"]["listed_duplicates"], ["same"])
        self.assertEqual(d["counts"]["unlisted"], 1)
        self.assertTrue(next(x for x in d["skills"] if x["used"])["aliases"])

    def test_distinct_session_names_share_file(self):
        f = self.skill("a", "brief")
        alias = self.root / "alias"
        alias.symlink_to(f.parent, target_is_directory=True)
        s = self.manifest([str(f), {"name": "plugin:brief", "path": str(alias / "SKILL.md")}])
        d, _ = self.report("--session", str(s))
        self.assertEqual(d["counts"]["listed_names"], 2)
        self.assertEqual(d["counts"]["files"], 1)
        self.assertEqual(d["counts"]["records"], 2)

    def test_missing_and_partial_session(self):
        self.skill("a", "a")
        rows, _, _ = self.scan()
        self.assertEqual(rows[0]["visibility"], "unknown")
        s = self.manifest({"complete": False, "skills": [{"path": "gone/SKILL.md", "name": "x:missing"}]})
        r, notes, mode = self.scan(s)
        self.assertEqual(mode, "partial")
        self.assertEqual({x["visibility"] for x in r}, {"unknown", "listed"})
        self.assertFalse(next(x for x in r if x["name"] == "x:missing")["readable"])
        self.assertEqual(len(notes), 1)

    def test_invalid_session_rejected(self):
        for malformed in ([{"path": ".env"}], [1], {"skills": [], "complete": "true"}):
            with self.assertRaises(ValueError):
                self.scan(self.manifest(malformed))

    def test_plugin_visibility(self):
        f = self.dir / ".codex/plugins/cache/example/widget/1.0/skills/paint/SKILL.md"
        f.parent.mkdir(parents=True)
        f.write_text("---\nname: paint\ndescription: >-\n  draw\n  circles\n---\n")
        rows, _, _ = discover.discover()
        r = next(x for x in rows if x["name"] == "widget:paint")
        self.assertEqual((r["description"], r["visibility"], r["origin"]), ("draw circles", "unknown", "plugin"))

    def test_static_lookup_never_executes_discovered_data(self):
        f = self.skill("a", "baidu-drive", "Talk to bdpan", "`python scripts/good.py` `scripts/escape.py`")
        script = f.parent / "scripts/good.py"
        script.parent.mkdir()
        script.write_text("SENSITIVE SCRIPT BODY")
        (script.parent / "escape.py").symlink_to(self.program("outside.py"))
        first = self.program("bin/bdpan")
        self.program("other/bdpan")
        self.program("bin/npm")
        with patch("commands.subprocess.Popen", side_effect=AssertionError("unexpected command")):
            rows, _, _ = self.scan()
            tools = commands.inspect(rows, path=os.pathsep.join([str(first.parent), str(self.dir / "other")]))
            self.assertEqual(len(next(t for t in tools if t["name"] == "bdpan")["paths"]), 2)
            self.assertEqual([t["name"] for t in tools if t["kind"] == "script"], ["scripts/good.py"])
            self.assertNotIn("SENSITIVE SCRIPT BODY", json.dumps(tools))

    def test_detect_declared_commands_but_never_execute_them(self):
        self.skill("wrapper", "wrapper", body="`command -v demo-utility`\nBash(demo-utility info)")
        self.program("bin/demo-utility")
        with patch("commands.probe", side_effect=AssertionError("should only inspect PATH")):
            tools = commands.inspect(self.scan()[0], do_probe=True)
        self.assertEqual([t["name"] for t in tools], ["demo-utility"])
        self.assertEqual(tools[0]["related"], ["wrapper"])
        self.assertEqual(tools[0]["status"], "located")

    def test_user_supplied_tools_never_probed(self):
        tool = self.program("bin/unrecognized")
        with patch("commands.subprocess.Popen", side_effect=AssertionError("unexpected command")):
            rows = commands.inspect([], do_probe=True, extras=[tool.name])
            self.assertEqual(rows[0]["status"], "located")
            with self.assertRaises(ValueError):
                commands.inspect([], extras=["x;touch something"])

    def test_untrusted_path_skipped(self):
        fake = self.program("bin/gh")
        with patch("commands.subprocess.Popen", side_effect=AssertionError("unexpected command")):
            self.assertEqual(commands.probe("gh", fake, str(fake.parent))[2], "skipped")

    def test_version_parsing_and_mismatch(self):
        self.skill("baidu", "baidu-drive")
        (self.root / "baidu/VERSION").write_text("v1.2.0")
        self.program("bin/bdpan")
        rows, _, _ = self.scan()
        with patch("commands.probe", return_value=("3.9.0", "1.10.0", "verified")):
            tools = commands.inspect(rows, do_probe=True)
        self.assertTrue(rows[0]["notes"])
        self.assertEqual(tools[0]["status"], "verified")
        self.assertIn("1.10.0", tools[0]["notes"][0])

    def test_cached_npx_is_not_global(self):
        root = self.dir / ".npm/_npx/example/node_modules"
        entry = self.program(".npm/_npx/example/node_modules/@larksuite/whiteboard-cli/bin/run.js")
        (entry.parents[1] / "package.json").write_text('{"version":"2.4.6"}')
        (root / ".bin").mkdir()
        (root / ".bin/whiteboard-cli").symlink_to(entry)
        self.skill("board", "lark-whiteboard-cli")
        tools = commands.inspect(self.scan()[0])
        cached = next(x for x in tools if x["kind"] == "npx")
        self.assertEqual(cached["status"], "cached")
        self.assertEqual(cached["paths"][0]["package"], "2.4.6")
        self.assertEqual(next(x for x in tools if x["name"] == "lark-cli")["status"], "missing")

    def test_report_escapes_untrusted_content(self):
        payload = "</script><script>alert(7)</script>"
        self.skill("demo", "hello", payload, "SECRET BODY")
        self.skill("private", "private", "token=abcdef1234")
        result, html = self.report("--mode", "skills")
        self.assertEqual(result["counts"]["listed"], None)
        self.assertNotIn(payload, html)
        self.assertNotIn("abcdef1234", html)
        self.assertNotIn("SECRET BODY", html)
        self.assertNotIn(str(self.dir), html)
        self.assertEqual((self.dir / "out/inventory.html").stat().st_mode & 0o777, 0o600)
        self.assertEqual(result["tools"], [])

    def test_no_overwrite_or_description_leak(self):
        self.skill("local", "local", "unique private phrase")
        d, html = self.report("--no-descriptions")
        self.assertNotIn("unique private phrase", html)
        self.assertNotIn("unique private phrase", json.dumps(d))
        with self.assertRaises(FileExistsError):
            inventory.save(d, self.dir / "out")
        self.assertEqual((self.dir / "out/inventory.html").read_text(), html)

    def test_cli_only(self):
        self.skill("git", "github-stars-sync")
        self.program("bin/gh")
        d, _ = self.report("--mode", "cli")
        self.assertEqual(d["skills"], [])
        self.assertEqual(d["tools"][0]["related"], ["github-stars-sync"])
        self.assertEqual(d["counts"]["commands"], 1)


if __name__ == "__main__":
    unittest.main()
