"""Distinguish session evidence from disk discovery. No external dependencies."""
from __future__ import annotations

import ast
import json
import os
from pathlib import Path
import re
from collections import Counter


def display(path):
    """Abbreviate $HOME only at a path boundary."""
    path = str(path)
    home = str(Path.home())
    return "~" + path[len(home):] if path == home or path.startswith(home + os.sep) else path


def file_text(path, limit=131072):
    try:
        if path.is_file():
            with path.open("rb") as stream:
                return stream.read(limit).decode("utf-8-sig", "replace")
    except (OSError, ValueError):
        pass
    return ""


def safe_line(value):
    # Suppress likely inline credentials in metadata, including URL query strings.
    value = " ".join(str(value).split()).replace(str(Path.home()) + os.sep, "~/")
    value = re.sub(r"https?://[^\s]+", "[URL]", value)
    if re.search(r"(?i)bearer\s+\S+|(?:password|secret|token|api[_ -]?key)\s*[:=]\s*\S+"
                 r"|(?:gh[pousr]_|github_pat_|sk-|AKIA)[A-Za-z0-9_-]{12,}", value):
        return "[redacted]"
    return value[:800]


def frontmatter(text):
    """Parse only top-level scalar fields in ordinary SKILL.md frontmatter."""
    text = text.replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return {}
    end = re.search(r"(?m)^(?:---|\.\.\.)[ \t]*$", text[4:])
    if not end:
        return {}
    lines = text[4:4 + end.start()].splitlines()
    fields = {}
    for idx, line in enumerate(lines):
        m = re.match(r"^(name|description|version):[ \t]*(.*)$", line)
        if not m:
            continue
        key, value = m.group(1), m.group(2).strip()
        if re.fullmatch(r"[|>][-+0-9]*(?:\s+#.*)?", value):
            value = ""
        suffix = []
        for extra in lines[idx + 1:]:
            if extra and not extra[0].isspace():
                break
            if extra.strip() and not extra.lstrip().startswith("#"):
                suffix.append(extra.strip())
        value = " ".join([value] + suffix).strip()
        if value.startswith(("'", '"')):
            try:
                value = ast.literal_eval(value)
            except (ValueError, SyntaxError):
                value = value.strip("'\"")
        else:
            value = value.partition(" #")[0]
        if isinstance(value, str):
            fields[key] = safe_line(value)
    return fields


def session_entries(filename):
    if filename is None:
        return None, False
    doc = json.loads(filename.read_text(encoding="utf-8-sig"))
    complete = True
    if isinstance(doc, dict):
        complete = doc.get("complete", True)
        doc = doc.get("skills")
    if not isinstance(doc, list) or not isinstance(complete, bool):
        raise ValueError("session must be an array, or {skills: [...], complete: true/false}")
    entries = []
    for index, item in enumerate(doc, 1):
        if isinstance(item, str):
            item = {"path": item}
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            raise ValueError(f"session entry {index} requires a path")
        path = Path(item["path"]).expanduser()
        if path.name != "SKILL.md":
            raise ValueError(f"session entry {index} must point to a SKILL.md file")
        if not path.is_absolute():
            path = filename.resolve().parent / path
        if not isinstance(item.get("used", False), bool) or not isinstance(item.get("name", ""), str):
            raise ValueError(f"invalid session metadata at entry {index}")
        entries.append((path, safe_line(item.get("name", "")), item.get("used", False)))
    return entries, complete


def default_roots():
    home = Path.home()
    codex = Path(os.getenv("CODEX_HOME") or home / ".codex").expanduser().absolute()
    roots = [(codex / "skills" / ".system", "system"), (codex / "skills", "user"),
             (home / ".agents/skills", "user")]
    cwd = Path.cwd()
    for directory in [cwd, *cwd.parents]:
        if directory == home:
            break
        roots.append((directory / ".agents/skills", "project"))
        if (directory / ".git").exists():
            break
    # The presence of a versioned plugin directory does not establish activation.
    for path in sorted((codex / "plugins/cache").glob("*/*/*/skills")):
        roots.append((path, "plugin"))
    return roots


def candidates(root):
    """Inspect known skill directories only. Do not search entire repositories."""
    if (root / "SKILL.md").is_file():
        yield root / "SKILL.md"
    for pattern in ("*/SKILL.md", "*/skills/*/SKILL.md", "*/skills/*/references/*/SKILL.md"):
        for path in sorted(root.glob(pattern)):
            if not any(part.startswith(".") for part in path.relative_to(root).parts):
                yield path


def category(name, path):
    family = name.split(":", 1)[0]
    for prefix, label in (("lark-", "Lark / 飞书"), ("asc-", "App Store Connect"),
                          ("arkcli-", "Ark / 火山方舟"), ("dingtalk-", "DingTalk / 钉钉"),
                          ("wecomcli-", "WeCom / 企业微信"), ("edgeone-", "EdgeOne Makers")):
        if family.startswith(prefix):
            return label
    if path.parent.name.startswith("chatcut-"):
        return "ChatCut"
    if ":" in name:
        return family
    if ".system" in path.parts:
        return "Codex"
    if re.search("data-|sql-|pipeline|evaluation|analysis", name):
        return "Data / 数据"
    if re.search("video|image|frame|media|slide|design|draw|motion|avatar|cover", name):
        return "Creative / 创作"
    return "Other / 其他"


def discover(roots=None, session=None):
    entries, complete = session_entries(session)
    indexed = {}
    by_target = {}
    problems = []

    def add(path, origin, name="", used=False, listed=False):
        path = path.absolute()
        try:
            key = path.resolve()
        except (RuntimeError, OSError):
            problems.append("Unresolvable link: " + display(path))
            return
        # A host may expose one file under two different qualified skill names.
        # A disk alias alone, in contrast, never adds a new entry.
        existing = by_target.get(key, [])
        if existing and not listed:
            for prior in existing:
                if display(path) not in prior["aliases"] and display(path) != prior["path"]:
                    prior["aliases"].append(display(path))
                if prior["origin"] == "session":
                    prior["origin"] = origin
            return
        text = file_text(path)
        meta = frontmatter(text)
        if not text and not listed:
            problems.append("Empty or unreadable: " + display(path))
        if not text and listed:
            problems.append("Session file missing or unreadable: " + display(path))
        if text and not meta.get("name"):
            problems.append("Using a fallback name: " + display(path))
        if not name:
            name = meta.get("name") or path.parent.name
            if "plugins" in path.parts and "cache" in path.parts and "skills" in path.parts:
                pos = len(path.parts) - 1 - path.parts[::-1].index("skills")
                if pos >= 2 and ":" not in name:
                    name = path.parts[pos - 2] + ":" + name
        version = meta.get("version", "")
        if not version:
            version = file_text(path.parent / "VERSION", 128).strip()
        if not re.fullmatch(r"v?\d[\w.+-]{0,48}", version):
            version = ""
        ident = (key, name)
        if ident in indexed:
            prior = indexed[ident]
            prior["used"] |= used
            if display(path) not in prior["aliases"] and display(path) != prior["path"]:
                prior["aliases"].append(display(path))
            return
        indexed[ident] = {
            "name": name, "path": display(path), "target": display(key), "aliases": [],
            "origin": origin, "category": category(name, path), "description": meta.get("description", ""),
            "version": version, "readable": bool(text), "used": used,
            "visibility": "listed" if listed else "unlisted" if complete else "unknown",
            "commands": [], "notes": [],
        }

        by_target.setdefault(key, []).append(indexed[ident])

    for path, name, used in entries or []:
        add(path, "session", name, used, listed=True)
    for root, origin in roots if roots is not None else default_roots():
        if root.is_dir():
            for path in candidates(root):
                add(path, origin)

    records = sorted(indexed.values(), key=lambda x: (x["name"].casefold(), x["path"]))
    names = Counter(row["name"] for row in records)
    listed_names = Counter(row["name"] for row in records if row["visibility"] == "listed")
    for row in records:
        row["duplicate"] = names[row["name"]] > 1
        row["session_duplicate"] = listed_names[row["name"]] > 1 and row["visibility"] == "listed"
    return records, problems, "none" if entries is None else "complete" if complete else "partial"
