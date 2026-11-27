"""随手修台账索引工具：解析台账、生成索引、按文件比对命中条目、校验索引是否最新。"""
import argparse
import os
import re
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

# 项目根取脚本所在目录的上一级：本脚本须放在项目根的一级子目录下（如 scripts/）
REPO_ROOT = Path(__file__).resolve().parent.parent
LEDGER_PATH = REPO_ROOT / ".rules" / "quickfix" / "LEDGER.md"
INDEX_PATH = LEDGER_PATH.parent / "INDEX.md"

# 只解析「## 条目」小节之后的条目：台账头部说明里的格式示例不会被当成条目
ENTRIES_HEADING = "## 条目"
ENTRY_HEADING = re.compile(r"^### Q-(\d{4,})$")
FILE_FIELD = re.compile(r"^`([^`]+)`$")
SOURCE_SUFFIX = re.compile(r"^(.*?)\s*｜\s*入账：(\d{4}-\d{2}-\d{2})$")
# 「位置」里的行号形态：file:line、第 N 行、L12、行号 12、line 12
LINE_NUMBER = re.compile(
    r":\d{1,5}\b|第\s*\d+\s*行|\bL\d+\b|行号\s*\d+|\blines?\s*\d+", re.IGNORECASE
)
CATEGORY_DEFAULT = "一般"
CATEGORY_HARDENING = "加固类"
REQUIRED_FIELDS = ("文件", "位置", "问题", "建议", "验证", "来源")
OPTIONAL_FIELDS = ("类别",)


class LedgerError(ValueError):
    """台账内容不合规。"""


@dataclass(frozen=True)
class Entry:
    """台账里的一条待随手修条目。"""

    number: int
    path: str
    location: str
    problem: str
    suggestion: str
    verify: str
    source: str
    added_on: str
    category: str = CATEGORY_DEFAULT


def _repo_relative(resolved: Path) -> str:
    """把已解析的路径写成仓库相对路径（正斜杠）；仓库之外的路径返回绝对路径。"""
    try:
        return resolved.relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return resolved.as_posix()


def _normalize_input(raw: str) -> str:
    """规范用户给的路径：相对路径先按当前目录找，找不到再按仓库根目录找。"""
    given = Path(raw)
    if not given.is_absolute():
        under_cwd = Path.cwd() / given
        given = under_cwd if under_cwd.exists() else REPO_ROOT / given
    return _repo_relative(given.resolve())


def _path_key(normalized: str) -> str:
    """比较路径用的键：Windows 下不区分大小写。"""
    return os.path.normcase(normalized)


def _resolve_within_repo(normalized: str) -> Path:
    """把规范化后的路径（仓库相对或绝对）还原成文件系统路径，相对路径按仓库根目录解析。"""
    given = Path(normalized)
    return given if given.is_absolute() else REPO_ROOT / given


def _build_entry(number: int, fields: dict[str, str]) -> Entry:
    """由一条的字段字典组装条目，逐项校验格式。"""
    label = f"Q-{number:04d}"
    for name in REQUIRED_FIELDS:
        if not fields.get(name):
            raise LedgerError(f"{label}：缺少必填项「{name}」")
    unknown = sorted(set(fields) - set(REQUIRED_FIELDS) - set(OPTIONAL_FIELDS))
    if unknown:
        raise LedgerError(f"{label}：出现未定义的字段 {unknown}")

    file_match = FILE_FIELD.match(fields["文件"])
    if not file_match:
        raise LedgerError(f"{label}：「文件」须写成反引号包裹的仓库相对路径")
    path = file_match.group(1).strip().replace("\\", "/")
    is_absolute = path.startswith("/") or bool(re.match(r"^[A-Za-z]:", path))
    if is_absolute or ".." in path.split("/"):
        raise LedgerError(f"{label}：「文件」须是仓库相对路径，不得用绝对路径或「..」：{path}")
    if not (REPO_ROOT / path).exists():
        raise LedgerError(
            f"{label}：「文件」指向的路径不存在（文件已改名或删除的，改路径或销账）：{path}"
        )

    if LINE_NUMBER.search(fields["位置"]):
        raise LedgerError(
            f"{label}：「位置」不写行号，写函数名或标识名：{fields['位置']}"
        )

    source_match = SOURCE_SUFFIX.match(fields["来源"])
    if not source_match or not source_match.group(1).strip():
        raise LedgerError(f"{label}：「来源」须写成「来源文字 ｜ 入账：YYYY-MM-DD」")
    added_on = source_match.group(2)
    try:
        date.fromisoformat(added_on)
    except ValueError:
        raise LedgerError(f"{label}：入账日期不是有效日期：{added_on}") from None

    category = fields.get("类别") or CATEGORY_DEFAULT
    if category not in (CATEGORY_DEFAULT, CATEGORY_HARDENING):
        raise LedgerError(
            f"{label}：「类别」只能写「{CATEGORY_HARDENING}」，一般条目不写这一行：{category}"
        )

    return Entry(
        number=number,
        path=path,
        location=fields["位置"],
        problem=fields["问题"],
        suggestion=fields["建议"],
        verify=fields["验证"],
        source=source_match.group(1).strip(),
        added_on=added_on,
        category=category,
    )


def parse_ledger(text: str) -> list[Entry]:
    """解析台账全文并逐条校验；不合规时抛 LedgerError，返回的条目按编号升序。"""
    lines = text.splitlines()
    for start, line in enumerate(lines):
        if line.strip() == ENTRIES_HEADING:
            break
    else:
        raise LedgerError(f"台账缺少「{ENTRIES_HEADING}」小节")

    entries: list[Entry] = []
    fields: dict[str, str] = {}
    number: int | None = None
    last_number = 0
    for index in range(start + 1, len(lines)):
        line = lines[index]
        if line.startswith("## "):
            break
        heading = ENTRY_HEADING.match(line.strip())
        if heading:
            if number is not None:
                entries.append(_build_entry(number, fields))
            number = int(heading.group(1))
            if number <= last_number:
                raise LedgerError(
                    f"第 {index + 1} 行：编号 Q-{number:04d} 重复或倒退"
                    f"（上一个是 Q-{last_number:04d}），编号只增不减、不得复用"
                )
            last_number = number
            fields = {}
            continue
        if number is None or not line.strip():
            continue
        body = line.strip()
        if not body.startswith("- "):
            raise LedgerError(
                f"第 {index + 1} 行：条目里出现无法识别的行，条目只接受「- 字段：内容」"
            )
        name, separator, value = body[2:].partition("：")
        if not separator:
            raise LedgerError(
                f"第 {index + 1} 行：缺少全角冒号「：」，条目只接受「- 字段：内容」"
            )
        fields[name.strip()] = value.strip()
    if number is not None:
        entries.append(_build_entry(number, fields))
    return entries


def load_ledger(ledger_path: Path | None = None) -> list[Entry]:
    """读取并解析台账文件。"""
    path = ledger_path or LEDGER_PATH
    if not path.exists():
        raise LedgerError(f"找不到台账文件：{path}")
    with open(path, encoding="utf-8") as handle:
        return parse_ledger(handle.read())


def select_entries(entries: list[Entry], paths: list[str]) -> list[Entry]:
    """挑出登记在给定文件上的条目，路径不区分大小写与斜杠方向。"""
    wanted = {_path_key(_normalize_input(raw)) for raw in paths}
    return [
        entry
        for entry in entries
        if _path_key(_repo_relative((REPO_ROOT / entry.path).resolve())) in wanted
    ]


def format_entry(entry: Entry) -> str:
    """把一条条目排成给人读的几行；加固类带标注。"""
    tag = f"｜{entry.category}" if entry.category != CATEGORY_DEFAULT else ""
    return (
        f"【Q-{entry.number:04d}{tag}】{entry.path}\n"
        f"  位置：{entry.location}\n"
        f"  问题：{entry.problem}\n"
        f"  建议：{entry.suggestion}\n"
        f"  验证：{entry.verify}\n"
    )


def build_index(entries: list[Entry]) -> str:
    """由条目列表生成索引全文：按文件路径归并，条数多的在前，同样多时最早入账的在前。"""
    grouped: dict[str, list[Entry]] = {}
    for entry in entries:
        grouped.setdefault(entry.path, []).append(entry)
    ordered = sorted(
        grouped.items(),
        key=lambda item: (
            -len(item[1]),
            min(entry.added_on for entry in item[1]),
            item[0],
        ),
    )

    output = [
        "# 随手修台账索引（INDEX.md）",
        "",
        "> 本文件由 `scripts/quickfix_index.py build` 从 `LEDGER.md` 生成，不得手改。",
        "> 改了台账后重新生成；治理检查会校验本文件与台账一致。",
        "",
        f"共 {len(entries)} 条，涉及 {len(ordered)} 个文件。",
        "",
        "| 文件 | 条数 | 最早入账 | 条目 |",
        "|---|---|---|---|",
    ]
    for path, items in ordered:
        items = sorted(items, key=lambda entry: entry.number)
        numbers = "、".join(
            f"Q-{entry.number:04d}"
            + ("（加固类）" if entry.category != CATEGORY_DEFAULT else "")
            for entry in items
        )
        earliest = min(entry.added_on for entry in items)
        output.append(f"| `{path}` | {len(items)} | {earliest} | {numbers} |")
    output.append("")
    return "\n".join(output)


def write_index(text: str, index_path: Path | None = None) -> None:
    """写入索引文件（统一 LF 换行）。"""
    path = index_path or INDEX_PATH
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def verify_index(ledger_path: Path | None = None, index_path: Path | None = None) -> list[str]:
    """返回索引与台账不一致之处，空列表表示一致；台账不合规时抛 LedgerError。"""
    expected = build_index(load_ledger(ledger_path))
    path = index_path or INDEX_PATH
    if not path.exists():
        return [f"索引文件不存在：{path}"]
    # 按通用换行读入：换行符风格不同不算不一致
    with open(path, encoding="utf-8") as handle:
        actual = handle.read()
    if actual.rstrip("\n") != expected.rstrip("\n"):
        return ["索引内容与台账不一致：索引被手改，或改了台账后没有重新生成"]
    return []


def _display(path: Path) -> str:
    """仓库内的路径显示成相对路径，仓库外显示绝对路径。"""
    try:
        return path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


def main(argv: list[str] | None = None) -> int:
    """命令行入口：build 重新生成索引；check 列出给定文件上的条目；verify 校验一致性。"""
    parser = argparse.ArgumentParser(description="随手修台账索引工具")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("build", help="按台账重新生成索引 INDEX.md")
    check = commands.add_parser("check", help="列出登记在给定文件上的条目")
    check.add_argument("paths", nargs="+", metavar="文件路径")
    commands.add_parser("verify", help="校验台账格式与索引一致性，不一致时退出码为 1")
    args = parser.parse_args(argv)

    # 管道与重定向下按 UTF-8 输出，避免中文在 GBK 代码页下乱码
    if getattr(sys.stdout, "encoding", "") and sys.stdout.encoding.lower() != "utf-8":
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")

    try:
        if args.command == "build":
            entries = load_ledger()
            write_index(build_index(entries))
            print(f"已按台账重新生成索引：{_display(INDEX_PATH)}（{len(entries)} 条）")
        elif args.command == "check":
            normalized = {raw: _normalize_input(raw) for raw in args.paths}
            hits = select_entries(load_ledger(), args.paths)
            print(f"随手修台账命中 {len(hits)} 条（核对 {len(normalized)} 个文件）。")
            for entry in hits:
                print(format_entry(entry))
            missing = [
                raw
                for raw, value in normalized.items()
                if not _resolve_within_repo(value).exists()
            ]
            if missing:
                print("提醒：以下路径在仓库里找不到，请核对是否写错：")
                for raw in missing:
                    print(f"  - {raw}")
        else:
            problems = verify_index()
            if problems:
                for problem in problems:
                    print(problem, file=sys.stderr)
                return 1
            print("随手修台账格式合规，索引与台账一致。")
    except LedgerError as exc:
        print(f"随手修台账有误：{exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
