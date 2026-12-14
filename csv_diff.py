#!/usr/bin/env python3
"""Compare two CSV exports by key and write a standalone HTML report."""

import argparse
import csv
import sys
from dataclasses import dataclass
from html import escape
from pathlib import Path
from tempfile import NamedTemporaryFile


Key = tuple[str, ...]


@dataclass
class Row:
    line: int
    values: dict[str, str]


@dataclass
class Table:
    path: Path
    columns: list[str]
    rows: dict[Key, Row]


def read_table(path: Path, keys: list[str], encoding: str) -> Table:
    rows: dict[Key, Row] = {}
    with path.open(encoding=encoding, newline="") as source:
        reader = csv.reader(source, strict=True)
        start_line = 1
        try:
            columns = next(reader, [])
            if not columns or any(not column.strip() for column in columns):
                raise ValueError(f"{path}：首行须包含列名，列名不能为空。")
            if len(set(columns)) != len(columns):
                raise ValueError(f"{path}：表头包含重复列名。")
            missing = [key for key in keys if key not in columns]
            if missing:
                raise ValueError(f"{path}：缺少主键列 {', '.join(missing)}。")

            while True:
                start_line = reader.line_num + 1
                cells = next(reader, None)
                if cells is None:
                    break
                if not cells:
                    continue
                if len(cells) != len(columns):
                    raise ValueError(
                        f"{path} 第 {start_line} 行：应有 {len(columns)} 列，"
                        f"实际有 {len(cells)} 列。"
                    )
                values = dict(zip(columns, cells))
                key = tuple(values[column] for column in keys)
                if any(not part.strip() for part in key):
                    raise ValueError(f"{path} 第 {start_line} 行：主键值为空。")
                if key in rows:
                    raise ValueError(
                        f"{path} 第 {start_line} 行：主键 {key!r} 重复，"
                        f"首次出现在第 {rows[key].line} 行。"
                    )
                rows[key] = Row(start_line, values)
        except UnicodeDecodeError as exc:
            raise ValueError(
                f"{path}：无法用 {encoding} 解码，请检查文件编码。"
            ) from exc
        except csv.Error as exc:
            raise ValueError(
                f"{path} 第 {start_line} 行附近：CSV 格式错误（{exc}）。"
            ) from exc
    return Table(path, columns, rows)


def cell(value: str) -> str:
    if value == "":
        return '<td><span class="empty">（空）</span></td>'
    return f'<td><span class="value">{escape(value)}</span></td>'


def render_table(columns: list[str], rows: list[tuple[str, ...]]) -> str:
    if not rows:
        return '<p class="empty">无</p>'
    headers = "".join(f'<th scope="col">{escape(column)}</th>' for column in columns)
    body = "\n".join("<tr>" + "".join(map(cell, row)) + "</tr>" for row in rows)
    return (
        '<div class="table-wrap" tabindex="0" role="region" aria-label="明细表">'
        f"<table><thead><tr>{headers}</tr></thead><tbody>\n{body}\n"
        "</tbody></table></div>"
    )


def column_list(columns: list[str]) -> str:
    if not columns:
        return '<span class="empty">无</span>'
    return "、".join(f'<span class="value">{escape(column)}</span>' for column in columns)


STYLES = """
:root { color-scheme: light; font-family: "Microsoft YaHei", "PingFang SC", sans-serif;
        color: #17263b; background: #f3f6fa; }
* { box-sizing: border-box; }
body { max-width: 74rem; margin: auto; padding: clamp(1rem, 4vw, 3rem); line-height: 1.55; }
header { border-top: .25rem solid #1c5670; padding-top: 1rem; }
h1 { font-size: clamp(1.9rem, 4vw, 2.9rem); margin: 0 0 1rem; }
h2 { font-size: 1.2rem; margin: 0 0 .75rem; }
.sources { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 14rem), 1fr));
           gap: .75rem 1.5rem; margin: 0; }
dt { color: #4d5e74; font-size: .875rem; }
dd { margin: .2rem 0 0; overflow-wrap: anywhere; }
.metrics { display: grid; grid-template-columns: repeat(auto-fit, minmax(7rem, 1fr));
           gap: .65rem; margin: 1.4rem 0; }
.metrics div, section { background: white; border: 1px solid #d7dfe9; border-radius: .65rem; }
.metrics div { padding: .65rem .85rem; }
.metrics dd { font-size: 1.55rem; font-weight: 700; font-variant-numeric: tabular-nums; }
.metrics a { color: #154e68; text-underline-offset: .2em; }
section { padding: clamp(.85rem, 3vw, 1.4rem); margin: .75rem 0; }
section p { margin: .35rem 0; }
.table-wrap { overflow: auto; }
table { width: 100%; border-collapse: collapse; font-size: .925rem; text-align: left; }
th { background: #edf3f8; }
th, td { padding: .65rem .75rem; border-bottom: 1px solid #e1e6ed;
         vertical-align: top; overflow-wrap: anywhere; }
tr:last-child td { border-bottom: 0; }
.value, th { white-space: pre-wrap; }
.empty { color: #526177; }
"""


def render_report(old: Table, new: Table, keys: list[str]) -> tuple[str, str]:
    removed_rows = [
        tuple(row.values[column] for column in old.columns)
        for key, row in old.rows.items()
        if key not in new.rows
    ]
    added_rows = [
        tuple(row.values[column] for column in new.columns)
        for key, row in new.rows.items()
        if key not in old.rows
    ]
    old_columns, new_columns = set(old.columns), set(new.columns)
    compared = [col for col in old.columns if col in new_columns and col not in keys]
    removed_columns = [col for col in old.columns if col not in new_columns]
    added_columns = [col for col in new.columns if col not in old_columns]
    changes = []
    changed_count = 0
    for key, old_row in old.rows.items():
        new_row = new.rows.get(key)
        if new_row is None:
            continue
        row_changes = [
            (*key, col, old_row.values[col], new_row.values[col])
            for col in compared
            if old_row.values[col] != new_row.values[col]
        ]
        if row_changes:
            changed_count += 1
            changes.extend(row_changes)
    unchanged_count = len(old.rows) - len(removed_rows) - changed_count
    summary = (
        f"新增 {len(added_rows)} 条，删除 {len(removed_rows)} 条，"
        f"修改 {changed_count} 条，共有列未变 {unchanged_count} 条。"
    )
    report = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>CSV 差异报告</title>
<style>{STYLES}</style>
</head>
<body>
<header>
  <h1>CSV 差异报告</h1>
  <dl class="sources">
    <div><dt>旧文件</dt><dd>{escape(old.path.name)} · {len(old.rows)} 条</dd></div>
    <div><dt>新文件</dt><dd>{escape(new.path.name)} · {len(new.rows)} 条</dd></div>
    <div><dt>主键</dt><dd>{column_list(keys)}</dd></div>
  </dl>
</header>
<main>
  <dl class="metrics">
    <div><dt><a href="#added">新增记录</a></dt><dd>{len(added_rows)}</dd></div>
    <div><dt><a href="#removed">删除记录</a></dt><dd>{len(removed_rows)}</dd></div>
    <div><dt><a href="#changed">修改记录</a></dt><dd>{changed_count}</dd></div>
    <div><dt>共有列未变</dt><dd>{unchanged_count}</dd></div>
  </dl>
  <section>
    <h2>列结构</h2>
    <p>共有比较列：{column_list(compared)}</p>
    <p>新增列：{column_list(added_columns)}</p>
    <p>删除列：{column_list(removed_columns)}</p>
  </section>
  <section id="changed">
    <h2>修改明细 · {len(changes)} 个单元格</h2>
    {render_table([*keys, "字段", "旧值", "新值"], changes)}
  </section>
  <section id="added">
    <h2>新增明细</h2>
    {render_table(new.columns, added_rows)}
  </section>
  <section id="removed">
    <h2>删除明细</h2>
    {render_table(old.columns, removed_rows)}
  </section>
</main>
</body>
</html>
"""
    return report, summary


def write_report(output: Path, report: str) -> None:
    temporary_path = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=output.parent, delete=False
        ) as temporary:
            temporary_path = Path(temporary.name)
            temporary.write(report)
        temporary_path.replace(output)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="按主键比较两份 CSV，生成 HTML 差异报告。")
    parser.add_argument("old", type=Path, help="旧版 CSV 文件")
    parser.add_argument("new", type=Path, help="新版 CSV 文件")
    parser.add_argument("--key", action="append", required=True, help="主键列名，可重复指定")
    parser.add_argument(
        "-o", "--output", type=Path, default=Path("report.html"),
        help="HTML 输出路径（默认 report.html）",
    )
    for side, label in (("old", "旧"), ("new", "新")):
        parser.add_argument(
            f"--{side}-encoding", choices=["utf-8-sig", "gb18030"],
            default="utf-8-sig", help=f"{label}文件编码（默认 UTF-8，可带 BOM）",
        )
    args = parser.parse_args()

    if len(set(args.key)) != len(args.key):
        parser.error("主键列只能指定一次。")
    if args.output.suffix.lower() not in {".html", ".htm"}:
        parser.error("输出文件扩展名须为 .html 或 .htm。")

    try:
        for source in (args.old, args.new):
            if args.output.exists() and source.exists() and args.output.samefile(source):
                raise ValueError("输出路径指向一个输入文件。")
        old = read_table(args.old, args.key, args.old_encoding)
        new = read_table(args.new, args.key, args.new_encoding)
        report, summary = render_report(old, new, args.key)
        write_report(args.output, report)
    except (OSError, ValueError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2

    print(summary)
    print(f"报告已写入 {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
