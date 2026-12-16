#!/usr/bin/env python3
"""Build a private local inventory. Only --probe launches external programs."""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime
import json
import os
from pathlib import Path
import sys

import commands
from discover import discover, display


def make_report(args):
    roots = [(p.expanduser().absolute(), "custom") for p in args.root] if args.root else None
    skills, diagnostics, evidence = discover(roots, args.session)
    listed = [row for row in skills if row["visibility"] == "listed"]
    relevant = listed if evidence == "complete" else skills
    tools = []
    if args.mode != "skills":
        tools = commands.inspect(relevant, do_probe=args.probe, extras=args.command)
    programs = [t for t in tools if t["kind"] == "command"]
    # Counts always specify what was counted. An absent manifest is not an empty session.
    counts = {
        "files": len({s["target"] for s in skills}),
        "records": len(skills),
        "readable": len({s["target"] for s in skills if s["readable"]}),
        "listed": len(listed) if evidence != "none" else None,
        "listed_names": len({s["name"] for s in listed}) if evidence != "none" else None,
        "listed_duplicates": sorted(n for n, c in Counter(s["name"] for s in listed).items() if c > 1),
        "unlisted": sum(s["visibility"] == "unlisted" for s in skills),
        "commands": sum(bool(t["paths"]) for t in programs),
        "verified": sum(t["status"] == "verified" for t in programs),
        "scripts": sum(t["kind"] == "script" for t in tools),
        "cached": sum(t["status"] == "cached" for t in tools),
        "missing": sum(t["status"] == "missing" for t in tools),
    }
    if args.no_descriptions:
        for item in skills:
            item["description"] = ""
    return {
        "format": 1, "date": datetime.now().astimezone().isoformat(timespec="seconds"),
        "language": args.lang, "mode": args.mode, "session": evidence, "probed": args.probe,
        "counts": counts, "skills": skills if args.mode != "cli" else [], "tools": tools,
        "diagnostics": diagnostics,
    }


def page(report):
    template = (Path(__file__).resolve().parents[1] / "assets/report.html").read_text(encoding="utf-8")
    payload = json.dumps(report, ensure_ascii=True, separators=(",", ":"))
    # Keep untrusted strings out of the HTML parser, including script end tags.
    return template.replace("__INVENTORY_DATA__", payload.replace("<", "\\u003c").replace(">", "\\u003e")
                            .replace("&", "\\u0026"))


def save(report, directory, include_json=False):
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    files = {directory / "inventory.html": page(report)}
    if include_json:
        files[directory / "inventory.json"] = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    for filename in files:
        if filename.exists() or filename.is_symlink():
            raise FileExistsError(f"Use a fresh output directory. Already exists: {display(filename)}")
    for filename, contents in files.items():
        fd = os.open(filename, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(contents)
    return list(files)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mode", choices=("both", "skills", "cli"), default="both")
    p.add_argument("--session", type=Path, help="JSON with visible skill names and SKILL.md paths")
    p.add_argument("--root", action="append", type=Path, help="repeatable skills directory, replaces defaults")
    p.add_argument("--command", action="append", default=[], help="also locate this command by name")
    p.add_argument("--probe", action="store_true", help="run fixed version queries in recognized installation paths")
    p.add_argument("--no-descriptions", action="store_true", help="omit skill descriptions from both outputs")
    p.add_argument("--json", action="store_true", help="write inventory.json beside inventory.html")
    p.add_argument("--lang", choices=("zh", "en"), default="zh")
    p.add_argument("--out", type=Path, help="new directory for private output")
    args = p.parse_args(argv)
    if os.name != "posix":
        p.error("Use macOS or Linux with Python 3.9+.")
    if args.mode == "skills" and (args.probe or args.command):
        p.error("--probe and --command require --mode cli or both")
    for root in args.root or []:
        if not root.expanduser().is_dir():
            p.error("not a skill directory: " + display(root))
    directory = (args.out or Path("reports") / datetime.now().strftime("%Y%m%d-%H%M%S")).expanduser()
    try:
        report = make_report(args)
        files = save(report, directory, args.json)
    except (OSError, ValueError, RuntimeError) as error:
        p.error(str(error))
    print(json.dumps({"session": report["session"], "mode": args.mode, **report["counts"],
                      "diagnostics": len(report["diagnostics"]),
                      "reports": [display(f.resolve()) for f in files]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
