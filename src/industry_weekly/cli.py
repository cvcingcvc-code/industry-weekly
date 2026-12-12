"""命令行入口。

用法示例：
    industry-weekly run --client demo-manufacturing --week latest
    industry-weekly run --client demo-textile --week 2026-W49 --no-qa
    industry-weekly qa --client demo-manufacturing --week latest --samples 5
    industry-weekly doctor
    industry-weekly sources
    industry-weekly cost
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from industry_weekly import collect_meta, paths
from industry_weekly.config import (
    ConfigError,
    list_clients,
    load_env,
    load_llm_config,
    load_sources,
)
from industry_weekly.pipeline import RunOptions, run


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="industry-weekly",
        description="行业舆情与竞品周报自动生成系统",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version="industry-weekly 0.1.0")
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="生成一期周报")
    p_run.add_argument(
        "--client",
        required=True,
        help="客户 id（config/clients 下的文件名），或 all 表示全部客户",
    )
    p_run.add_argument("--week", default="latest", help="latest 或 2026-W49")
    p_run.add_argument("--send", action="store_true", help="真实发送邮件（需再确认）")
    p_run.add_argument("--yes", action="store_true", help="配合 --send 使用，表示已确认")
    p_run.add_argument("--no-qa", action="store_true", help="跳过 QA 抽样核实")
    p_run.add_argument("--qa-samples", type=int, default=5, help="QA 抽样条数")
    p_run.add_argument("--no-playwright", action="store_true", help="QA 只用 httpx 抓正文")
    p_run.add_argument("--dry-run", action="store_true", help="不写 cost.csv")
    p_run.add_argument("--limit-sources", type=int, default=None, help="只跑前 N 个源（调试用）")
    p_run.add_argument("--out", default=None, help="输出根目录，默认 reports/")

    p_qa = sub.add_parser("qa", help="对已有报告补跑抽样核实")
    p_qa.add_argument("--client", required=True)
    p_qa.add_argument("--week", default="latest")
    p_qa.add_argument("--samples", type=int, default=5)
    p_qa.add_argument("--no-playwright", action="store_true")

    sub.add_parser("doctor", help="检查环境与配置")
    sub.add_parser("sources", help="列出数据源与开关状态")
    sub.add_parser("clients", help="列出客户配置")
    sub.add_parser("cost", help="汇总 reports/cost.csv")
    return parser


def _print_result(result) -> None:
    bar = "-" * 68
    print(bar)
    for msg in result.messages:
        print(f"  {msg}")
    if result.errors:
        print(bar)
        print("  警告 / 错误：")
        for err in result.errors:
            print(f"    ! {err}")
    print(bar)
    if result.bundle:
        b = result.bundle
        print(f"  客户：{b.client_name}　周期：{b.week_label}　条目：{len(b.items)}")
        print(f"  耗时：{result.duration_sec:.1f}s　成本：¥{result.cost.get('total_cost_cny', 0)}")
        if result.files:
            print("  产物：")
            for key, label in (
                ("markdown", "Markdown"),
                ("html", "HTML"),
                ("pdf", "PDF"),
                ("social", "社交版"),
            ):
                value = result.files.get(key)
                if value:
                    print(f"    {label:9s} {value}")
            if not result.files.get("pdf"):
                reason = (result.files.get("pdf_error") or "").split("；")[0]
                print(f"    {'PDF':9s} 未生成（{reason[:70]}）")
            if result.mail.get("draft"):
                print(f"    {'邮件草稿':9s} {result.mail['draft']}")
        if result.qa_path:
            qs = result.qa_summary
            print(f"  QA：{qs.get('passed')}/{qs.get('sampled')} 通过 -> {result.qa_path}")
    print(bar)


def cmd_doctor() -> int:
    load_env()
    snap = collect_meta.environment_snapshot()
    print("=" * 68)
    print("  环境检查 doctor")
    print("=" * 68)
    print(f"  操作系统       {snap['os']}")
    print(f"  Python         {snap['python']}")
    print(f"  解释器路径     {snap['python_exe']}")
    print(f"  Git            {snap['git'] or '未检测到'}")
    print(f"  仓库根         {snap['repo_root']}")
    print(f"  缓存根         {snap['cache_root']}")
    print("  磁盘：")
    for disk in snap["disks"]:
        if "error" in disk:
            print(f"    {disk['path']}  {disk['error']}")
        else:
            print(f"    {disk['path']}  总计 {disk['total_gb']}GB  剩余 {disk['free_gb']}GB")

    cfg = load_llm_config()
    print("  LLM：")
    if cfg.enabled:
        print(f"    已配置  base_url={cfg.base_url}  model={cfg.model}  并发={cfg.concurrency}")
    else:
        print("    未配置（LLM_BASE_URL / LLM_API_KEY / LLM_MODEL 不全），将使用规则模式")

    try:
        sources = load_sources()
        enabled = [s for s in sources if s.enabled]
        print(f"  数据源         {len(sources)} 个，启用 {len(enabled)} 个")
    except ConfigError as exc:
        print(f"  数据源         配置错误：{exc}")

    clients = list_clients()
    print(f"  客户配置       {len(clients)} 个：{', '.join(clients) or '(无)'}")
    print("=" * 68)
    return 0


def cmd_sources() -> int:
    load_env()
    sources = load_sources()
    print(f"{'ID':28s} {'类型':5s} {'状态':4s} {'分类':14s} 名称")
    print("-" * 92)
    for s in sources:
        flag = "开" if s.enabled else "关"
        print(f"{s.id:28s} {s.kind:5s} {flag:4s} {s.category_hint:14s} {s.name}")
        if s.note:
            print(f"{'':28s} 备注：{s.note}")
    on = sum(1 for s in sources if s.enabled)
    print("-" * 92)
    print(f"共 {len(sources)} 个源，启用 {on} 个")
    return 0


def cmd_clients() -> int:
    load_env()
    ids = list_clients()
    if not ids:
        print("没有客户配置")
        return 0
    from industry_weekly.config import load_client

    for cid in ids:
        c = load_client(cid)
        print(f"{cid}")
        print(f"  名称：{c.name}　行业：{c.industry}")
        print(
            f"  关键词 {len(c.keywords)} 个，竞品 {len(c.competitor_names)} 个，阈值 {c.score_threshold}"
        )
    return 0


def cmd_cost() -> int:
    from industry_weekly import cost as cost_mod

    csv_path = paths.reports_root() / "cost.csv"
    if not csv_path.exists():
        print(f"尚无成本记录：{csv_path}")
        return 0
    stats = cost_mod.summarize_costs(csv_path)
    print(f"{'期数':6} {int(stats['reports'])}")
    print(f"{'累计成本':8} ¥{stats['total_cost_cny']}")
    print(f"{'平均每期':8} ¥{stats['avg_cost_cny']}")
    print(f"\n明细：{csv_path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "doctor":
        return cmd_doctor()
    if args.command == "sources":
        return cmd_sources()
    if args.command == "clients":
        return cmd_clients()
    if args.command == "cost":
        return cmd_cost()

    load_env()

    if args.command == "run":
        # --client all：串行跑全部客户。单个客户失败不中断其余客户，
        # 因为定时任务最怕「一个客户配置坏了，整周都没出报告」。
        if args.client.strip().lower() == "all":
            clients = list_clients()
            if not clients:
                print("config/clients 下没有客户配置", file=sys.stderr)
                return 2
            print(f"共 {len(clients)} 个客户，串行生成：{', '.join(clients)}")
            failures: list[str] = []
            for cid in clients:
                print()
                print(f"### {cid}")
                options = RunOptions(
                    client_id=cid,
                    week=args.week,
                    send=args.send,
                    confirmed=args.yes,
                    do_qa=not args.no_qa,
                    qa_samples=args.qa_samples,
                    use_playwright=not args.no_playwright,
                    out_root=Path(args.out) if args.out else None,
                    dry_run=args.dry_run,
                    limit_sources=args.limit_sources,
                )
                try:
                    result = run(options)
                except ConfigError as exc:
                    print(f"  配置错误：{exc}", file=sys.stderr)
                    failures.append(cid)
                    continue
                _print_result(result)
                if not result.ok:
                    failures.append(cid)
            if failures:
                print()
                print(f"以下客户未成功：{', '.join(failures)}", file=sys.stderr)
                return 1
            return 0

        options = RunOptions(
            client_id=args.client,
            week=args.week,
            send=args.send,
            confirmed=args.yes,
            do_qa=not args.no_qa,
            qa_samples=args.qa_samples,
            use_playwright=not args.no_playwright,
            out_root=Path(args.out) if args.out else None,
            dry_run=args.dry_run,
            limit_sources=args.limit_sources,
        )
        try:
            result = run(options)
        except ConfigError as exc:
            print(f"配置错误：{exc}", file=sys.stderr)
            return 2
        _print_result(result)
        return 0 if result.ok else 1

    if args.command == "qa":
        from industry_weekly.pipeline import run_qa_only

        try:
            info = run_qa_only(
                args.client, args.week, args.samples, use_playwright=not args.no_playwright
            )
        except FileNotFoundError as exc:
            print(f"找不到报告：{exc}", file=sys.stderr)
            return 2
        print(f"QA 完成：{info['passed']}/{info['sampled']} 通过 -> {info['path']}")
        return 0

    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
