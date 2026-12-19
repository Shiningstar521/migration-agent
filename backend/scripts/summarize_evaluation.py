"""Render a compact Markdown summary from a Stage 8 evaluation report JSON."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

MODEL_METHODS = ("one_shot", "agent", "agent_no_repair")
METHOD_ORDER = ("source_baseline", "direct_upgrade", "codemod", "reference_patch", *MODEL_METHODS)


def _pad(value: Any, places: int = 2) -> str:
    if value is None:
        return "—"
    return f"{float(value):.{places}f}"


def _percent(value: float) -> str:
    return f"{value * 100:.1f}%"


def _failures(categories: dict[str, int]) -> str:
    return ", ".join(
        f"{name}: {count}"
        for name, count in sorted(categories.items(), key=lambda item: (-item[1], item[0]))
        if name != "pass"
    )


def render_markdown(report: dict[str, Any]) -> str:
    summary = report.get("summary", {})
    by_method = summary.get("overall_by_method", {})
    lines = [
        "### 方案总览",
        "",
        "| 方案 | 运行数 | 通过数 | 独立验收通过率 | 需人工接管比例 | 平均耗时(s) | 中位耗时(s) | 平均 tokens | 估算费用非峰/峰 (CNY) |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for method in METHOD_ORDER:
        item = by_method.get(method)
        if not item:
            continue
        cost = item["estimated_cost_cny"]
        lines.append(
            "| {method} | {runs} | {passed} | {pass_rate} | {takeover} | {mean_s} | "
            "{median_s} | {tokens} | {off:.4f} / {peak:.4f} |".format(
                method=method,
                runs=item["runs"],
                passed=item["passed"],
                pass_rate=_percent(item["pass_rate"]),
                takeover=_percent(item["manual_takeover_rate"]),
                mean_s=_pad(item["mean_elapsed_seconds"]),
                median_s=_pad(item["median_elapsed_seconds"]),
                tokens=_pad(item["mean_total_tokens"], 0),
                off=cost["off_peak_total"],
                peak=cost["peak_total"],
            )
        )
    lines.extend(
        [
            "",
            "### 分任务结果",
            "",
            "| 任务 | 方案 | 运行数 | 通过数 | 通过率 | 平均耗时(s) | 平均 tokens | 平均费用非峰/峰 (CNY) | 失败类别 |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
        ]
    )
    by_task = summary.get("by_task_method", {})
    for task in report.get("tasks", []):
        task_name = task["name"]
        for method in METHOD_ORDER:
            item = by_task.get(task_name, {}).get(method)
            if not item:
                continue
            cost = item["estimated_cost_cny"]
            lines.append(
                "| {task} | {method} | {runs} | {passed} | {rate} | {sec} | {tokens} | "
                "{off:.4f} / {peak:.4f} | {fail} |".format(
                    task=task_name,
                    method=method,
                    runs=item["runs"],
                    passed=item["passed"],
                    rate=_percent(item["pass_rate"]),
                    sec=_pad(item["mean_elapsed_seconds"]),
                    tokens=_pad(item["mean_total_tokens"], 0),
                    off=cost["off_peak_mean"],
                    peak=cost["peak_mean"],
                    fail=_failures(item["failure_categories"]) or "—",
                )
            )
    lines.extend(
        [
            "",
            "### 逐次模型方案结果",
            "",
            "| 任务 | 方案 | 次数 | 状态 | 失败类别 | 耗时(s) | 模型/工具调用 | tokens | 费用非峰/峰 (CNY) |",
            "| --- | --- | ---: | --- | --- | ---: | ---: | ---: | ---: |",
        ]
    )
    for run in report.get("runs", []):
        if run["method"] not in MODEL_METHODS:
            continue
        cost = run["estimated_cost_cny"]
        lines.append(
            "| {task} | {method} | {rep} | {status} | {category} | {sec} | {models}/{tools} | "
            "{tokens} | {off:.4f} / {peak:.4f} |".format(
                task=run["task"],
                method=run["method"],
                rep=run.get("repetition"),
                status=run.get("status"),
                category=run.get("failure_category"),
                sec=_pad(run.get("elapsed_seconds")),
                models=run.get("model_calls", 0),
                tools=run.get("tool_calls", 0),
                tokens=run.get("total_tokens", 0),
                off=cost["off_peak_cny"],
                peak=cost["peak_cny"],
            )
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    args = parser.parse_args(argv)
    report = json.loads(args.report.read_text(encoding="utf-8"))
    print(render_markdown(report), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
