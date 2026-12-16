# Codex Inventory

[中文](README.md) · [Skill](skills/codex-inventory/SKILL.md) · [MIT](LICENSE)

Search the skills visible in a Codex session and the command-line tools on your machine in one offline HTML report. Check for duplicate names, follow related tools, see which executable comes first on PATH and compare installed versions. The interface supports Chinese and English.

Requires Python 3.9+ on macOS or Linux. The scanner uses the Python standard library.

## Install

```sh
git clone --depth 1 https://github.com/Tangwei227/codex-inventory.git
cd codex-inventory
dest="${CODEX_HOME:-$HOME/.codex}/skills/codex-inventory"
mkdir -p "$(dirname "$dest")" && mkdir "$dest" && cp -R skills/codex-inventory/. "$dest/"
```

The copy stops if the destination exists. Try this prompt in a new Codex session.

> Use $codex-inventory to list the skills in this session, find their CLI tools and generate a searchable English report.

## Run independently

```sh
python3 -B skills/codex-inventory/scripts/inventory.py --lang en --json
```

The default scan checks Codex user and system skills, `~/.agents/skills`, applicable project skill directories and the Codex plugin cache. It looks up known tools on PATH and checks for selected npx cache entries and scripts referenced by skills. The associations are hints. Other project dependencies can still be required.

| Option | Behavior |
| --- | --- |
| `--mode skills`, `--mode cli`, `--mode both` | Choose one view or both. |
| `--session FILE` | Compare files to a host-supplied catalog. |
| `--root DIR` | Replace the default skill roots. Repeat for additional roots. |
| `--command NAME` | Look for an additional command on PATH. Repeatable. |
| `--probe` | Execute selected version checks on a trusted machine. |
| `--lang en` | Start in English. The default is Chinese. |
| `--out DIR` | Choose a fresh output folder. Existing reports are protected. |
| `--json` | Write structured JSON alongside HTML. |
| `--no-descriptions` | Omit descriptions. Names and paths remain visible. |

### Session evidence

Within Codex, the skill guides the assistant to build a private manifest from the currently visible catalog. A standalone scan cannot infer which skills a session exposes. Pass a JSON file with paths relative to the manifest, absolute paths or paths beginning with `~/`.

```json
{
  "complete": false,
  "skills": [
    { "name": "notes", "path": "~/.codex/skills/notes/SKILL.md", "used": true },
    { "name": "demo:brief", "path": "./skills/brief/SKILL.md" }
  ]
}
```

Use `complete: true` or a bare array only for an exhaustive catalog. Otherwise unlisted files retain unknown visibility. Set `used` only with evidence. The scanner merges symlink aliases while preserving distinct names supplied by the host. The metadata reader handles common top-level scalar fields and folded descriptions. Complex YAML can need manual review.

### Privacy and verification

Reports stay local. Review names, paths and descriptions before sharing. The default scan does not launch discovered programs. Optional probing runs fixed version queries from recognized installation paths using a temporary home, a small environment and timeouts. This is best-effort isolation. Third-party programs can still write files or access the network. Version output does not verify authentication or account access.

Run `python3 -B -m unittest discover -s tests -v` from the checkout. Tests use synthetic fixtures and require no service accounts.
