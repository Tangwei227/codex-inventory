# Codex Inventory

**把本次会话能用的 Skills 和本机配套 CLI，放到一张可搜索的离线清单里。**

[English](README.en.md) · [Skill 入口](skills/codex-inventory/SKILL.md) · [MIT](LICENSE)

适用于 macOS、Linux 和 Python 3.9+。仅使用 Python 标准库。报告可用浏览器离线打开，支持中英文切换、按来源筛选和 Skills ↔ CLI 关联跳转。

![使用虚构示例数据生成的 Codex Inventory 技能清单](docs/preview.png)

## 在 Codex 中使用

安装后，在新会话中试试这句话。

```text
用 $codex-inventory 盘点当前可用的技能和配套 CLI，生成离线清单。
```

也可以只问一个问题。

- 哪些技能同名？哪些来自插件，哪些是我自己安装的？
- 只看本地 CLI。检查安装路径和版本，列出 PATH 上的其他副本。
- 只扫描文件，生成英文报告，省略技能描述。

## 安装

在终端执行以下命令。它只复制技能目录，会在目标已存在时停止。

```sh
git clone --depth 1 https://github.com/Tangwei227/codex-inventory.git
cd codex-inventory
dest="${CODEX_HOME:-$HOME/.codex}/skills/codex-inventory"
mkdir -p "$(dirname "$dest")" && mkdir "$dest" && cp -R skills/codex-inventory/. "$dest/"
```

在 Windows 上可在具备独立 Python 环境的 WSL 内尝试。报告反映运行脚本的环境。原生 Windows 尚未支持。

## 在终端独立运行

在仓库根目录运行。命令会打印报告路径及统计数字。

```sh
python3 -B skills/codex-inventory/scripts/inventory.py --json
```

| 目标 | 参数 |
| --- | --- |
| 只看技能或只看命令 | `--mode skills` 或 `--mode cli`，默认 `both` |
| 对照本次会话 | `--session ./session.local.json` |
| 改用指定技能目录 | `--root ./skills`，可多次指定，会替代默认目录 |
| 额外定位一个命令 | `--command my-cli`，可重复 |
| 在可信环境实测版本 | `--probe` |
| 省略技能描述 | `--no-descriptions` |
| 指定界面语言 | `--lang zh` 或 `--lang en` |
| 导出机器可读数据 | `--json` |
| 指定新建的输出目录 | `--out ./reports/audit-01`，已有报告受保护 |

### 如何区分可用、安装和使用

默认检查 Codex 个人技能、系统技能、`~/.agents/skills`、适用的项目 `.agents/skills` 和 Codex 插件缓存。磁盘扫描只能说明找到了文件。当前会话能否调用某项技能，取决于宿主提供的目录。

在 Codex 中使用时，由助手根据当前可见目录创建临时清单。独立运行时也可以传入自己的 JSON。相对路径从清单所在目录解析。

```json
{
  "complete": false,
  "skills": [
    { "name": "notes", "path": "~/.codex/skills/notes/SKILL.md", "used": true },
    { "name": "demo:brief", "path": "./skills/brief/SKILL.md" }
  ]
}
```

- 没有清单或清单不完整时，未列到的技能显示为“会话未知”。只有完整清单才能判定“未列入会话”。`used` 需要实际使用证据。
- 只提供条目数组意味着清单完整。符号链接指向同一文件时合并路径。宿主用不同名称暴露同一文件时，两个名称都会显示。
- 会话别名带命名空间时，保留完整的 `插件名:技能名`。缺失文件及无法解析的元数据会显示提示。元数据解析器支持常见的顶层文本字段，不覆盖完整 YAML 语法。

### CLI 的检查范围

按 PATH 顺序列出常见工具、配套命令和另外指定的程序。单独识别技能中提及的脚本和部分 npx 包的本地缓存。工具关联来自内置映射和有限的命令声明识别，实际运行还可能需要其他依赖。完整会话清单会限定关联范围，常用命令仍从 PATH 查找。

默认只读取文件和元数据。`--probe` 会执行内置名单中符合路径条件的版本查询，使用临时工作目录、精简的环境变量和超时。它不会执行技能文字中的任意命令。第三方程序仍可能自行联网或写入文件。只在可信的环境开启这项检查。工具能输出版本号，也可能仍需登录或配置权限。

### 隐私和测试

HTML 自带样式与脚本。报告可能包含本地路径、内部项目名和技能描述，默认保存在 `reports/` 下。分享前请检查输出，尤其是可选的 JSON。`--no-descriptions` 仍会保留名称和路径。仓库中的预览图只使用虚构示例。

```sh
python3 -B -m unittest discover -s tests -v
```

测试使用临时目录和模拟工具，不需要真实账号。欢迎提交可复现的最小示例。请勿附上未脱敏的清单、个人目录或凭据。
