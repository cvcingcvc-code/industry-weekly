"""编排：抓取 -> 去重 -> 打分 -> 过滤 -> 摘要 -> 趋势 -> 渲染 -> 成本 -> QA。"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from industry_weekly import collect_meta, mailer, paths, qa, renderer, scorer
from industry_weekly import cost as cost_mod
from industry_weekly.collector import Collector
from industry_weekly.config import (
    ClientConfig,
    Source,
    load_branding,
    load_llm_config,
    load_sources,
)
from industry_weekly.dedup import deduplicate
from industry_weekly.models import ReportBundle, Signal, TrendItem
from industry_weekly.weeks import week_range


@dataclass
class RunOptions:
    client_id: str
    week: str = "latest"
    send: bool = False
    confirmed: bool = False
    do_qa: bool = True
    qa_samples: int = 5
    use_playwright: bool = True
    out_root: Path | None = None
    dry_run: bool = False
    limit_sources: int | None = None


@dataclass
class RunResult:
    ok: bool
    bundle: ReportBundle | None = None
    out_dir: Path | None = None
    files: dict[str, Any] = field(default_factory=dict)
    cost: dict[str, Any] = field(default_factory=dict)
    qa_path: Path | None = None
    qa_summary: dict[str, Any] = field(default_factory=dict)
    mail: dict[str, Any] = field(default_factory=dict)
    duration_sec: float = 0.0
    messages: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _fallback_trends(items: list, mode: str) -> list[TrendItem]:
    """LLM 未给出趋势时的保守兜底：只描述本期分布，不做因果推断。"""
    if not items:
        return []
    from collections import Counter

    counter = Counter(i.category for i in items)
    top = counter.most_common(2)
    from industry_weekly.models import category_label

    lines = [
        TrendItem(
            text=f"本期信息集中在「{category_label(top[0][0])}」方向，共 {top[0][1]} 条，是本周主要变量。",
            basis=f"统计：{top[0][1]}/{len(items)} 条",
        )
    ]
    if len(top) > 1:
        lines.append(
            TrendItem(
                text=f"「{category_label(top[1][0])}」为次要方向（{top[1][1]} 条），变化幅度较小。",
                basis=f"统计：{top[1][1]}/{len(items)} 条",
            )
        )
    lines.append(
        TrendItem(
            text=(
                "本期为规则模式，趋势仅作分布描述，未包含因果判断；建议接入 LLM 后重跑。"
                if mode == "rule"
                else "其余方向未出现需要单独提示的变化。"
            ),
            basis="自动生成",
        )
    )
    return lines[:3]


def select_sources(all_sources: list[Source], client: ClientConfig) -> list[Source]:
    """按客户白名单与 overrides 过滤数据源。

    只改 enabled，其余字段必须完整保留 —— 必须用 replace 而非手工重建，
    否则 Source 新增字段会被静默丢弃（历史 bug：url_pattern / assume_recent
    丢失导致列表页类数据源永远采不到条目）。
    """
    whitelist = set(client.source_whitelist)
    picked: list[Source] = []
    for src in all_sources:
        if whitelist and src.id not in whitelist:
            continue
        picked.append(replace(src, enabled=client.source_overrides.get(src.id, src.enabled)))
    return picked


def run(options: RunOptions) -> RunResult:
    started = time.monotonic()
    result = RunResult(ok=False)

    # 1) 载入配置
    client = _load_client_safe(options.client_id)
    branding = load_branding()
    llm_cfg = load_llm_config()
    sources = select_sources(load_sources(), client)
    if options.limit_sources:
        sources = sources[: options.limit_sources]

    wr = week_range(week=options.week)
    result.messages.append(f"报告周期：{wr.label}（{wr.range_text}）")
    result.messages.append(
        f"数据源：共 {len(sources)} 个，启用 {sum(1 for s in sources if s.enabled)} 个"
    )

    # 2) 采集
    collector = Collector()
    collected = collector.collect(sources, week_end=wr.end, days=8)
    result.messages.append(
        f"采集完成：{len(collected.items)} 条原始条目，"
        f"{collected.requests_made} 次 HTTP 请求，{len(collected.errors)} 个源失败"
    )
    for err in collected.errors:
        result.errors.append(f"源 {err['source']} 失败：{err['error']}")

    # 3) 去重
    dedup = deduplicate(collected.items)
    result.messages.append(
        f"去重完成：保留 {len(dedup.kept)} 条，剔除 {dedup.removed_count} 条重复"
    )

    # 3.5) 详情页摘要补抓（仅对缺摘要的条目，受同一套限速约束）
    # 上限依据：同一域名 3 秒/次，28 条约 84 秒。周报场景可以接受，
    # 预算不足会让本可入选的条目退化成「仅有标题」，QA 无法核实。
    # preferred 同时带锚点：优先补「标题已点名行业品种」的条目，
    # 这部分最可能进入报告，也最需要摘要支撑。
    missing = sum(1 for i in dedup.kept if not i.snippet)
    if missing:
        preferred = list(client.keywords) + list(client.industry_anchors)
        filled = collector.enrich_snippets(dedup.kept, limit=28, preferred=preferred)
        result.messages.append(f"摘要补抓：{missing} 条缺摘要，成功补齐 {filled} 条")

    # 4) 打分 + 分类 + 摘要
    scored, llm_trends, score_stats = scorer.score_items(
        dedup.kept, client, llm_cfg if llm_cfg.enabled else None, wr.label
    )
    kept, dropped = scorer.filter_by_score(scored, client.score_threshold)
    result.messages.append(
        f"打分完成（{score_stats.mode} 模式）：保留 {len(kept)} 条，"
        f"低于 {client.score_threshold} 分剔除 {len(dropped)} 条"
    )
    if score_stats.errors:
        for e in score_stats.errors[:3]:
            result.errors.append(f"LLM 错误：{e}")

    # 5) 趋势
    trends: list[TrendItem] = []
    for raw in llm_trends:
        trends.append(TrendItem(text=raw, basis="LLM"))
    if not trends:
        trends = _fallback_trends(kept, score_stats.mode)

    # 5.5) 机会 / 风险 / 下周关注（规则归纳，每条带依据，标注为推测/建议）
    opp_raw, risk_raw, watch_raw = scorer.derive_signals(kept)
    opportunities = [Signal(**d) for d in opp_raw]
    risks = [Signal(**d) for d in risk_raw]
    watch_next = [Signal(**d) for d in watch_raw]

    # 6) 组装 bundle
    bundle = ReportBundle(
        client_id=client.client_id,
        client_name=client.name,
        industry=client.industry,
        week_label=wr.label,
        period_start=wr.start,
        period_end=wr.end,
        generated_at=datetime.now(),
        items=kept,
        trends=trends,
        opportunities=opportunities,
        risks=risks,
        watch_next=watch_next,
        mode=score_stats.mode,
        stats={
            "source_stats": collected.source_stats,
            "source_health": collected.health,
            "collected_total": len(collected.items),
            "deduped_total": len(dedup.kept),
            "dedup_removed": dedup.removed_count,
            "dropped_low_score": len(dropped),
            "requests_made": collected.requests_made,
            "score_notes": score_stats.notes,
        },
    )

    # 7) 渲染
    out_root = options.out_root or paths.reports_root()
    # 按「周/客户」分层，避免多客户互相覆盖 qa.md 与邮件草稿
    out_dir = out_root / wr.folder / client.client_id
    out_dir.mkdir(parents=True, exist_ok=True)
    files = renderer.render_all(bundle, client, branding, out_dir)
    result.files = files
    result.out_dir = out_dir
    result.messages.append(f"渲染完成：{renderer.formats_summary(files)} -> {out_dir}")
    if files.get("pdf_error"):
        result.errors.append(f"PDF：{files['pdf_error']}")

    # 8) 成本
    duration = time.monotonic() - started
    est = cost_mod.estimate_cost(
        score_stats.prompt_tokens,
        score_stats.completion_tokens,
        llm_cfg.price_input_cny_per_1m,
        llm_cfg.price_output_cny_per_1m,
    )
    n_kept = max(1, len(kept))
    csv_path = out_root / "cost.csv"
    qa_snapshot = result.qa_summary or {}
    row = {
        "date": datetime.now().strftime("%Y-%m-%d"),
        "client": client.client_id,
        "week": wr.label,
        "mode": score_stats.mode,
        "model": llm_cfg.model or "(rule)",
        "llm_calls": score_stats.llm_calls,
        "prompt_tokens": est.prompt_tokens,
        "completion_tokens": est.completion_tokens,
        "total_tokens": est.total_tokens,
        "input_cost_cny": f"{est.input_cost_cny:.6f}",
        "output_cost_cny": f"{est.output_cost_cny:.6f}",
        "total_cost_cny": f"{est.total_cost_cny:.6f}",
        "items_collected": len(collected.items),
        "items_deduped": len(dedup.kept),
        "items_kept": len(kept),
        "requests_made": collected.requests_made,
        "qa_sampled": qa_snapshot.get("sampled", ""),
        "qa_passed": qa_snapshot.get("passed", ""),
        "qa_rate": qa_snapshot.get("rate", ""),
        "duration_sec": f"{duration:.1f}",
        "cost_per_report_cny": f"{est.total_cost_cny:.6f}",
        "cost_per_item_cny": f"{est.total_cost_cny / n_kept:.6f}",
    }
    if not options.dry_run:
        cost_mod.append_cost_row(csv_path, row)
    result.cost = row
    result.messages.append(
        f"成本：{est.total_tokens} tokens ≈ ¥{est.total_cost_cny:.4f}"
        f"（输入 ¥{llm_cfg.price_input_cny_per_1m}/百万，输出 ¥{llm_cfg.price_output_cny_per_1m}/百万）"
    )

    # 9) QA
    if options.do_qa and kept:
        verdicts = qa.run_qa(kept, count=options.qa_samples, use_playwright=options.use_playwright)
        qa_md = qa.render_qa_markdown(
            verdicts,
            {
                "client_name": client.name,
                "week_label": wr.label,
                "seed": "固定随机（每次运行不同）",
            },
        )
        qa_path = out_dir / "qa.md"
        qa_path.write_text(qa_md, encoding="utf-8")
        passed = sum(1 for v in verdicts if v.passed)
        result.qa_path = qa_path
        result.qa_summary = {
            "sampled": len(verdicts),
            "passed": passed,
            "rate": round(passed / max(1, len(verdicts)), 3),
        }
        result.messages.append(
            f"QA 完成：抽样 {len(verdicts)} 条，通过 {passed} 条 -> {qa_path.name}"
        )
        result.qa_verdicts = verdicts  # type: ignore[attr-defined]

    # 10) 邮件草稿
    subject = mailer.build_subject(client.name, wr.label, len(kept), branding)
    draft = mailer.MailDraft(
        to=[branding.contact_email] if branding.contact_email else [],
        subject=subject,
        html_path=Path(files["html"]),
        text_path=Path(files["markdown"]),
    )
    eml = mailer.write_draft(draft, branding, out_dir)
    result.mail = {
        "draft": str(eml),
        "subject": subject,
        "warnings": draft.warnings,
        "sent": False,
    }
    if options.send:
        ok, msg = mailer.send(draft, branding, confirmed=options.confirmed)
        result.mail["sent"] = ok
        result.mail["send_message"] = msg
        result.messages.append(f"发送：{msg}")
    else:
        result.messages.append(f"邮件草稿已生成（未发送）：{eml.name}")

    # 11) 运行清单
    manifest = {
        "client": client.client_id,
        "client_name": client.name,
        "week": wr.label,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "mode": score_stats.mode,
        "mode_note": (
            "规则模式：未调用任何大模型，摘要与判断由关键词与原文句提取生成"
            if score_stats.mode == "rule"
            else f"LLM 模式：{llm_cfg.model}"
        ),
        "counts": {
            "collected": len(collected.items),
            "deduped": len(dedup.kept),
            "dedup_removed": dedup.removed_count,
            "dropped_low_score": len(dropped),
            "kept": len(kept),
            "untrusted_date": len(bundle.untrusted_date_items()),
        },
        "requests_made": collected.requests_made,
        "source_health": collected.health,
        "source_stats": collected.source_stats,
        "llm": {
            "enabled": llm_cfg.enabled,
            "model": llm_cfg.model or "(未启用)",
            "calls": score_stats.llm_calls,
            "failures": score_stats.llm_failures,
            "prompt_tokens": score_stats.prompt_tokens,
            "completion_tokens": score_stats.completion_tokens,
            "cost_note": (
                "未启用 LLM，token 消耗与费用为 0"
                if not llm_cfg.enabled
                else "按 .env 中的单价估算，实际以服务商账单为准"
            ),
        },
        "items": len(kept),
        "cost_cny": est.total_cost_cny,
        "tokens": est.total_tokens,
        "duration_sec": round(duration, 1),
        "qa": result.qa_summary,
        "files": {k: v for k, v in files.items() if k != "files"},
        "score_notes": score_stats.notes[:20],
        "environment": collect_meta.environment_snapshot(),
    }
    (out_dir / "run.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    result.bundle = bundle
    result.duration_sec = duration
    result.ok = True
    return result


def _load_client_safe(client_id: str) -> ClientConfig:
    from industry_weekly.config import load_client

    return load_client(client_id)


def run_qa_only(
    client_id: str, week: str, samples: int = 5, use_playwright: bool = True
) -> dict[str, Any]:
    """对已生成的报告补跑抽样核实（复用 run.json 与 Markdown 里的条目）。"""
    from industry_weekly.config import load_client
    from industry_weekly.models import NewsItem

    client = load_client(client_id)
    wr = week_range(week=week)
    out_dir = (paths.reports_root() / wr.folder / client_id).resolve()
    manifest_path = out_dir / "run.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"{manifest_path}（请先执行 run）")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    md_files = list(out_dir.glob(f"weekly-{client_id}-*.md"))
    if not md_files:
        raise FileNotFoundError(f"{out_dir} 下没有找到 {client_id} 的 Markdown 报告")

    # 从 Markdown 反解条目：标题 + 链接 + 摘要 + 影响
    text = md_files[0].read_text(encoding="utf-8")
    items: list[NewsItem] = []
    blocks = text.split("\n#### ")[1:]
    for block in blocks:
        lines = block.splitlines()
        if not lines:
            continue
        title = lines[0].split(". ", 1)[-1].strip()
        url = ""
        source_name = ""
        published = None
        summary = ""
        impact = ""
        for line in lines:
            stripped = line.strip()
            if stripped.startswith("- **原文链接**："):
                url = stripped.split("：", 1)[-1].strip().strip("<>")
            elif stripped.startswith("- **来源**："):
                raw = stripped.split("：", 1)[-1].strip()
                source_name = raw.split("·")[0].strip()
            elif stripped.startswith("- **摘要**："):
                summary = stripped.split("：", 1)[-1].strip()
            elif stripped.startswith("- **对客户的影响**："):
                impact = stripped.split("：", 1)[-1].strip()
        if url and title:
            items.append(
                NewsItem(
                    title=title,
                    url=url,
                    source_id=client_id,
                    source_name=source_name,
                    published=published,
                    summary=summary,
                    impact=impact,
                    score=int(manifest.get("items", 0) and 3) or 3,
                )
            )

    verdicts = qa.run_qa(items, count=samples, use_playwright=use_playwright)
    qa_md = qa.render_qa_markdown(
        verdicts,
        {"client_name": client.name, "week_label": wr.label, "seed": "补跑"},
    )
    qa_path = out_dir / "qa.md"
    qa_path.write_text(qa_md, encoding="utf-8")
    passed = sum(1 for v in verdicts if v.passed)
    return {
        "sampled": len(verdicts),
        "passed": passed,
        "path": str(qa_path),
        "items_found": len(items),
    }
