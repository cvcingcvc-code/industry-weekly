"""pipeline 配置装配层测试。

重点回归一个真实事故：select_sources 曾经手工重建 Source 对象，
漏掉 url_pattern / assume_recent，导致所有列表页类数据源
（品橙旅游、环球旅讯等）永远采不到条目，报告为空却不报错。
"""

from __future__ import annotations

from industry_weekly.config import ClientConfig, Source
from industry_weekly.pipeline import select_sources


def _src(sid: str, **kw) -> Source:
    base = {"id": sid, "name": sid, "kind": "html", "url": f"https://{sid}.example/"}
    base.update(kw)
    return Source(**base)


FULL = _src(
    "tourism-pinchain",
    selector="body",
    title_selector=".t",
    url_pattern="/article/",
    assume_recent=True,
    max_items=10,
    frequency_days=1,
    note="垂直媒体",
    category_hint="market",
    region="CN",
    lang="zh",
    enabled=False,
)


def test_override_enables_but_keeps_all_fields():
    """override 打开 enabled 时必须保留 url_pattern / assume_recent 等字段。"""
    client = ClientConfig(client_id="c", name="c", source_overrides={"tourism-pinchain": True})
    picked = select_sources([FULL], client)

    assert len(picked) == 1
    got = picked[0]
    assert got.enabled is True
    # 这三项是本次事故的核心：丢了就采不到条目
    assert got.url_pattern == "/article/"
    assert got.assume_recent is True
    assert got.selector == "body"
    assert got.title_selector == ".t"
    assert got.max_items == 10
    assert got.note == "垂直媒体"
    assert got.category_hint == "market"


def test_source_without_override_keeps_own_enabled():
    client = ClientConfig(client_id="c", name="c")
    disabled = _src("off", enabled=False)
    enabled = _src("on", enabled=True)

    picked = select_sources([disabled, enabled], client)

    assert [s.enabled for s in picked] == [False, True]


def test_override_can_disable_a_default_enabled_source():
    client = ClientConfig(client_id="c", name="c", source_overrides={"on": False})
    picked = select_sources([_src("on", enabled=True)], client)
    assert picked[0].enabled is False


def test_whitelist_filters_out_others():
    client = ClientConfig(client_id="c", name="c", source_whitelist=["keep"], source_overrides={})
    picked = select_sources([_src("keep"), _src("drop")], client)
    assert [s.id for s in picked] == ["keep"]


def test_empty_whitelist_means_all_sources():
    client = ClientConfig(client_id="c", name="c", source_whitelist=[])
    picked = select_sources([_src("a"), _src("b")], client)
    assert {s.id for s in picked} == {"a", "b"}


def test_unknown_override_id_is_ignored():
    """overrides 里出现已删除的数据源 id 时不应报错，也不应凭空造源。"""
    client = ClientConfig(client_id="c", name="c", source_overrides={"ghost": True})
    picked = select_sources([_src("real")], client)
    assert [s.id for s in picked] == ["real"]


def test_select_sources_does_not_mutate_input():
    """Source 是 frozen dataclass，但不能依赖它防止列表被复用污染。"""
    original = _src("x", enabled=False, url_pattern="/article/")
    before = (original.enabled, original.url_pattern)

    select_sources([original], ClientConfig(client_id="c", name="c", source_overrides={"x": True}))

    assert (original.enabled, original.url_pattern) == before
