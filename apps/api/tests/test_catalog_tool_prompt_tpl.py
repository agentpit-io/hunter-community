"""能力库工具详情「应用工具」· 模板非空 + 接口带出 prompt_tpl。

约定(`_22`):每个露给用户的工具都得有一句「用户会怎么说」——
用户点详情底部的「应用工具」,这句话会被填进新对话的输入框。
模板为空 → 详情不显示按钮;`internal_only` 的工具(模型编排用)不进能力列表。
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from app.routers.catalog import list_toolbox
from app.services import tool_catalog


def test_every_visible_tool_has_prompt_tpl():
    """CATALOG 里所有非内部工具都必须有非空模板。"""
    missing = [t.key for t in tool_catalog.CATALOG
               if not t.internal_only and not t.prompt_tpl.strip()]
    assert missing == [], f"这些工具缺 prompt_tpl: {missing}"


def test_internal_only_tools_are_not_pickable():
    for t in tool_catalog.CATALOG:
        if t.internal_only:
            assert t.prompt_tpl == "", f"{t.key} 是内部工具,不该有用户模板"
            assert tool_catalog.to_dict(t)["pickable"] is False


def test_to_dict_carries_prompt_tpl():
    d = tool_catalog.to_dict(tool_catalog.get("uzi_stock_deep_analysis"))
    assert d["prompt_tpl"] == "帮我深度分析 {股票}"
    assert d["pickable"] is True


def test_toolbox_endpoint_returns_prompt_tpl():
    """/catalog/toolbox 的实际响应里必须带 prompt_tpl。"""
    class _Req:
        state = SimpleNamespace(user_id=None)

    resp = asyncio.run(list_toolbox(_Req(), False))
    tools = [t for g in resp["groups"] for t in g["tools"]]
    assert tools, "工具箱不该为空"
    for t in tools:
        assert "prompt_tpl" in t
        assert "pickable" in t
    visible = [t for t in tools if t.get("pickable")]
    assert visible
    assert all(t["prompt_tpl"].strip() for t in visible)
