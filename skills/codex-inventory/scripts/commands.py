"""Link skill families to programs and inspect a bounded set of CLI entry points."""
from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import tempfile

from discover import display, file_text

# Each group is a public tool vocabulary. It contains no machine paths or versions.
GROUPS = {
    "Collaboration / 协作": "lark-cli dws wecom-cli ntn gh bdpan baidupan-cli remindctl lark-channel-bridge "
                            "obsidian-cli himalaya md2wechat zsxq-cli wechat-cli zlib",
    "Apps / 应用": "asc asa-cli xcrun xcodebuild xcodegen adb fastboot",
    "AI / 助手": "codex claude opencode copilot grok hermes openclaw mcporter lms dsh arkcli coze "
                 "redskill reasonix multica codexbar gemini aider ollama",
    "Development / 开发": "git rg jq docker kubectl postman edgeone cloudbase cloudflared tccli "
                           "supabase duckdb playwright vercel wrangler tmux yazi",
    "Creative / 媒体": "ffmpeg ffprobe ffplay yt-dlp pandoc pdfinfo pdftoppm soffice drawio "
                       "hypit sips magick x264 x265",
    "Runtime / 运行环境": "node npm npx pnpm corepack yarn bun python python3 pip pip3 uv uvx brew rustc cargo",
}
FAMILIES = {"lark-": "lark-cli", "dingtalk-": "dws", "wecomcli-": "wecom-cli",
            "asc-": "asc", "arkcli-": "arkcli", "edgeone-": "edgeone", "zlib:": "zlib"}
SKILL_TO_COMMANDS = {
    "baidu-drive": "bdpan", "github-stars-sync": "gh", "hypit": "hypit",
    "media-downloader": "yt-dlp ffmpeg", "drawio-skill": "drawio",
    "claude-to-im": "claude codex", "asc-xcode-build": "xcodebuild xcrun",
    "asc-screenshot-resize": "sips", "pdf:pdf": "pdfinfo pdftoppm",
}
# argv is fixed in source. Never run an argument or version check taken from a skill.
PROBES = {name: ("--version",) for name in (
    "asc lark-cli arkcli dws wecom-cli ntn gh bdpan baidupan-cli remindctl "
    "codex claude opencode copilot grok openclaw mcporter postman dsh edgeone "
    "hypit git node npm npx pnpm corepack python python3 pip pip3 uv uvx brew "
    "rg jq docker playwright yt-dlp pandoc xcodegen xcrun zlib redskill "
    "lark-channel-bridge obsidian-cli himalaya md2wechat zsxq-cli wechat-cli "
    "fastboot coze reasonix multica cloudbase cloudflared tccli supabase duckdb yazi "
    "soffice sips x264 x265 bun rustc cargo"
).split()}
PROBES.update({f"python3.{minor}": ("--version",) for minor in range(9, 16)})
PROBES.update({k: ("-version",) for k in ("ffmpeg", "ffprobe", "ffplay", "xcodebuild")})
PROBES.update({"pdfinfo": ("-v",), "pdftoppm": ("-v",), "go": ("version",),
               "kubectl": ("version", "--client=true"), "adb": ("version",),
               "redskill": ("-v",), "tmux": ("-V",)})
NPX = {
    "find-skills": ("skills", "skills"),
    "litefuse": ("litefuse-cli", "litefuse"),
    "langfuse": ("langfuse-cli", "langfuse"),
    "lark-whiteboard-cli": ("@larksuite/whiteboard-cli", "whiteboard-cli"),
    "remotion-best-practices": ("@remotion/cli", "remotion"),
    "hyperframes": ("hyperframes", "hyperframes"),
}
VERSION = re.compile(r"(?<![\w./-])v?(\d{1,6}(?:\.\d{1,6}){1,4}(?:[-+][a-zA-Z0-9.-]{1,32}|\.alpha[0-9]+)?[a-z]?)(?![\w/])")
SCRIPT = re.compile(r"""(?<![\w./-])((?:scripts/|bin/)?[\w.-]+\.(?:py|mjs|sh|js|ts))(?=[\s"'`)]|$)""")
NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.+-]{0,72}")


def declared_commands(text):
    """Recognize explicit availability checks. These hints are lookup-only."""
    result = set()
    patterns = [
        r"(?m)(?:^\s*(?:\$\s+)?|`|(?:&&|;|\|\|)\s*|\bif\s+)(?:command\s+-v|which)\s+([A-Za-z0-9][A-Za-z0-9_+.-]{0,64})(?=[\s`;|]|$)",
        r"\bBash\(([A-Za-z0-9][A-Za-z0-9_+.-]{0,64})(?:\s|:)",
    ]
    for pattern in patterns:
        result.update(re.findall(pattern, text))
    result -= {"echo", "cd", "true", "false", "command", "which", "test", "export", "env", "sh", "bash"}
    return sorted(result)[:16]


def locate(name, path):
    """Return different executable targets in shell lookup order."""
    locations = []
    seen = set()
    for directory in dict.fromkeys(path.split(os.pathsep)):
        if not directory:
            continue
        candidate = Path(directory) / name
        if not candidate.is_file() or not os.access(candidate, os.X_OK):
            continue
        try:
            target = candidate.resolve()
        except (RuntimeError, OSError):
            continue
        if target in seen:
            continue
        seen.add(target)
        locations.append((candidate.absolute(), target))
    return locations


def version_from_metadata(target):
    """Read package metadata without walking up into unrelated projects."""
    parts = target.parts
    if "Cellar" in parts and parts.index("Cellar") + 2 < len(parts):
        v = parts[parts.index("Cellar") + 2]
        if re.fullmatch(r"\d[\w.+_-]{0,48}", v):
            return v, "Homebrew"
    if "node_modules" in parts:
        for directory in target.parents:
            if directory.name == "node_modules":
                break
            v = package_version(directory / "package.json")
            if v:
                return v, "npm package"
    if ".app" in str(target) and target.parent.name == "MacOS":
        import plistlib
        f = target.parent.parent / "Info.plist"
        try:
            if f.is_file() and f.stat().st_size < 1048576:
                v = plistlib.loads(f.read_bytes()).get("CFBundleShortVersionString", "")
                if isinstance(v, str) and VERSION.fullmatch(v):
                    return v, "app"
        except (OSError, ValueError, plistlib.InvalidFileException):
            pass
    return "", ""


def package_version(f):
    try:
        v = json.loads(file_text(f, 65536)).get("version", "")
    except (AttributeError, ValueError):
        return ""
    return v if isinstance(v, str) and VERSION.fullmatch(v) else ""


def trusted_location(path):
    """Avoid running repo-local bin shims, relative or temporary PATH hits."""
    home = Path.home()
    bases = [Path(p) for p in ("/usr/bin", "/bin", "/usr/local", "/opt/homebrew",
                               "/opt/anaconda3", "/Applications", "/Library/Developer")]
    bases += [home / sub for sub in (".local", ".nvm", ".hermes", ".opencode", ".grok",
                                      ".cargo", ".cache/codex-runtimes", "Library/pnpm",
                                      ".bun", ".volta", ".pyenv")]
    return (path.is_absolute() and ".." not in path.parts and
            any(base in path.parents or path == base for base in bases))


def probe(name, path, search_path, timeout=5):
    """Best-effort isolation. This is not a security sandbox."""
    if name not in PROBES or not trusted_location(path) or not trusted_location(path.resolve()):
        return "", "", "skipped"
    with tempfile.TemporaryDirectory(prefix="inventory-") as tmp, tempfile.TemporaryFile() as log:
        dirs = [d for d in search_path.split(os.pathsep)
                if d and trusted_location(Path(d)) and trusted_location(Path(d).resolve())]
        env = dict(PATH=os.pathsep.join(dirs), HOME=tmp, TMPDIR=tmp, LANG="C",
                   XDG_CONFIG_HOME=tmp, XDG_DATA_HOME=tmp, XDG_CACHE_HOME=tmp,
                   CI="1", NO_COLOR="1", DO_NOT_TRACK="1", NO_UPDATE_NOTIFIER="1",
                   LARKSUITE_CLI_NO_UPDATE_NOTIFIER="1", LARKSUITE_CLI_NO_SKILLS_NOTIFIER="1",
                   HOMEBREW_NO_AUTO_UPDATE="1", GIT_TERMINAL_PROMPT="0", PIP_NO_INDEX="1",
                   COREPACK_ENABLE_NETWORK="0", NPM_CONFIG_OFFLINE="true",
                   HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1",
                   ALL_PROXY="http://127.0.0.1:1")
        corepack = Path.home() / ".cache/node/corepack"
        if name == "pnpm" and corepack.is_dir():
            env["COREPACK_HOME"] = str(corepack)
        try:
            proc = subprocess.Popen([str(path), *PROBES[name]], stdin=subprocess.DEVNULL,
                                    stdout=log, stderr=subprocess.STDOUT, cwd=tmp,
                                    env=env, start_new_session=True)
            try:
                code = proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()
                return "", "", "timeout"
        except OSError:
            return "", "", "failed"
        log.seek(0)
        output = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", log.read(32768).decode("utf-8", "replace"))
        if code:
            return "", "", "failed"
        minimum = re.search(r"baidu-drive\s*>=\s*v?(\d+\.\d+\.\d+)", output) if name == "bdpan" else None
        if name == "adb":
            output = next((line for line in output.splitlines() if line.startswith("Version ")), output)
        for line in output.splitlines():
            if name in ("xcrun", "sips"):
                numeric = re.fullmatch(r"(?:xcrun version |sips-)([0-9]{1,6})\.?\s*", line)
                if numeric:
                    return numeric.group(1), "", "verified"
            if name == "jq":
                line = line.removeprefix("jq-")
            if re.search(r"(?i)(warning|error|secret|token|password|https?://|^\d{4}-\d\d-|experimentalwarning)", line):
                continue
            hit = VERSION.search(line)
            if hit:
                return hit.group(1).rstrip("."), minimum.group(1) if minimum else "", "verified"
        return "", "", "no-version"


def script_paths(skill):
    """Only list files mentioned by a skill. Do not run them or follow links outside it."""
    f = Path(skill["target"]).expanduser()
    if not skill["readable"]:
        return []
    seen = set()
    for token in SCRIPT.findall(file_text(f)):
        arg = f.parent / token
        try:
            target = arg.resolve()
        except (OSError, RuntimeError):
            continue
        if (target in seen or f.parent not in target.parents or not arg.is_file()
                or token.startswith(".")):
            continue
        seen.add(target)
        yield token, target


def entry(name, group, kind, related):
    return dict(name=name, category=group, kind=kind, related=sorted(set(related)),
                status="missing", paths=[], notes=[])


def inspect(skills, *, do_probe=False, extras=(), path=None, npx_root=None):
    path = os.getenv("PATH", "") if path is None else path
    npx_root = npx_root or Path.home() / ".npm/_npx"
    associations, packages, scripts = defaultdict(list), defaultdict(list), {}
    catalog = {command: group for group, commands in GROUPS.items() for command in commands.split()}
    builtins = set(catalog)
    for name in extras:
        if not NAME.fullmatch(name):
            raise ValueError("additional commands must be simple executable names")
        catalog.setdefault(name, "Extra / 补充")
    for folder in dict.fromkeys(path.split(os.pathsep)):
        if folder and Path(folder).is_dir():
            for f in Path(folder).glob("python3.[0-9]*"):
                if re.fullmatch(r"python3\.\d{1,2}", f.name):
                    catalog[f.name] = catalog["python3"]
                    if f.name in PROBES:
                        builtins.add(f.name)
    for skill in skills:
        name = skill["name"]
        tools = set(SKILL_TO_COMMANDS.get(name, "").split())
        tools.update(cmd for p, cmd in FAMILIES.items() if name.startswith(p))
        if skill["readable"]:
            for hint in declared_commands(file_text(Path(skill["target"]).expanduser())):
                tools.add(hint)
                catalog.setdefault(hint, "Declared / 技能声明")
        if name in NPX:
            pkg = NPX[name]
            packages[pkg].append(name)
            tools.add("npx")
        for tool in sorted(tools):
            associations[tool].append(name)
            skill["commands"].append(tool)
        for token, target in script_paths(skill):
            row = scripts.setdefault(target, entry(token, "Scripts / 技能脚本", "script", []))
            row["status"] = "located"
            row["paths"] = [{"path": display(target), "target": display(target)}]
            row["related"].append(name)
            skill["commands"].append(token)

    def one(item):
        name, group = item
        found = locate(name, path)
        if not found and name not in associations and name not in extras:
            return None
        row = entry(name, group, "command", associations[name])
        for selected, target in found:
            package, source = version_from_metadata(target)
            version, minimum, status = "", "", "located"
            if do_probe and name in builtins and name in PROBES:
                version, minimum, status = probe(name, selected, path)
            row["paths"].append(dict(path=display(selected), target=display(target), version=version,
                                     package=package, source=source, status=status))
            if minimum:
                row["minimum"] = minimum
        if found:
            row["status"] = row["paths"][0]["status"]
        return row

    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = [r for r in pool.map(one, catalog.items()) if r]
    for row in rows:
        if "minimum" in row:
            minimum = row["minimum"]
            for s in skills:
                if s["name"] == "baidu-drive" and re.fullmatch(r"v?\d+\.\d+\.\d+", s["version"]):
                    if tuple(map(int, s["version"].lstrip("v").split("."))) < tuple(map(int, minimum.split("."))):
                        note = f"bdpan → baidu-drive ≥ {minimum} · local {s['version']}"
                        row["notes"].append(note)
                        s["notes"].append(note)

    for (package, binary), linked in packages.items():
        row = entry("npx " + (binary if binary == "remotion" else package),
                    "npm / 按需", "npx", linked)
        sources = [(p, "located") for p, _ in locate(binary, path)]
        for f in sorted(npx_root.glob("*/node_modules/" + package + "/package.json")):
            program = f.parents[len(package.split("/"))] / ".bin" / binary
            if program.is_file() and os.access(program, os.X_OK):
                sources.append((program, "cached"))
        for p, state in sources:
            v, src = version_from_metadata(p.resolve())
            row["paths"].append(dict(path=display(p), target=display(p.resolve()), package=v,
                                     source=src, status=state))
        if sources:
            row["status"] = sources[0][1]
        for s in skills:
            if s["name"] in linked:
                s["commands"].append(row["name"])
        rows.append(row)
    rows.extend(scripts.values())
    purposes = json.loads((Path(__file__).resolve().parents[1] / "assets/commands.json").read_text(encoding="utf-8"))
    for row in rows:
        lookup = re.sub(r"^(python|pip)3(?:\.\d+)?$", r"\1", row["name"])
        row["purpose"] = purposes.get(lookup, [])
    return sorted(rows, key=lambda r: (not r["related"], r["kind"], r["name"]))
