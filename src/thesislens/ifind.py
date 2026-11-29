"""Application-side client for the iFinD MCP Streamable HTTP endpoint."""

import asyncio
import json
import logging
import os
import re
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from dotenv import dotenv_values

from .client import PROJECT_ROOT


OFFICIAL_URL = "https://api-mcp.51ifind.com:8643/ds-mcp-servers/hexin-ifind-ds-mcp"
LAST = {"state": "unverified", "tools": 0}
NOTICE_TERMS = {
    "attribution": ("主营业务", "分产品", "分渠道", "系列酒", "销量", "成本", "经营情况", "产品结构", "利润变动"),
    "adjusted_profit": ("扣非", "扣除非经常性损益"),
    "nonrecurring": ("非经常性损益",),
}
INDICATORS = {"adjusted_profit": "扣除非经常性损益的归属于母公司股东净利润",
              "nonrecurring": "归属于母公司股东的非经常性损益", "valuation": "市盈率TTM、市净率MRQ"}
PUBLIC_PDF_HOSTS = {"static.cninfo.com.cn", "www.sse.com.cn", "big5.sse.com.cn", "www.szse.cn", "disc.static.szse.cn", "www.bse.cn"}


def settings():
    env = dotenv_values(PROJECT_ROOT / ".env") if (PROJECT_ROOT / ".env").is_file() else {}
    token = (os.getenv("IFIND_MCP_TOKEN") or env.get("IFIND_MCP_TOKEN") or "").strip()
    url = (os.getenv("IFIND_MCP_URL") or env.get("IFIND_MCP_URL") or OFFICIAL_URL).strip()
    return token, url


def enabled():
    value = os.getenv("IFIND_MCP_ENABLED")
    if value is None and (PROJECT_ROOT / ".env").is_file():
        value = dotenv_values(PROJECT_ROOT / ".env").get("IFIND_MCP_ENABLED")
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def status():
    if not enabled():
        return {"state": "disabled", "label": "已关闭"}
    token, url = settings()
    if not token:
        return {"state": "missing", "label": "未配置令牌"}
    if url.rstrip("/") != OFFICIAL_URL:
        return {"state": "invalid", "label": "服务地址与官方配置不符"}
    return {**LAST, "label": {"unverified": "已配置，待研究时验证", "connected": "已连接", "error": "上次连接失败"}[LAST["state"]]}


@asynccontextmanager
async def connect():
    import httpx
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client

    token, url = settings()
    if not enabled() or not token or url.rstrip("/") != OFFICIAL_URL:
        raise ValueError("iFinD configuration unavailable")
    # Transport logs can include a provider response or a session ID; diagnostics use only safe tags.
    logging.getLogger("mcp.client.streamable_http").setLevel(logging.CRITICAL)
    async with httpx.AsyncClient(headers={"Authorization": token}, follow_redirects=False,
                                 timeout=httpx.Timeout(12, connect=5)) as transport:
        async with streamable_http_client(url, http_client=transport, terminate_on_close=False) as (reader, writer, _):
            async with ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=12)) as session:
                info = await session.initialize()
                yield session, info


async def list_tools(session):
    tools = []
    cursor = None
    for _ in range(3):
        page = await session.list_tools(cursor=cursor)
        tools.extend(page.tools)
        cursor = page.nextCursor
        if not cursor:
            break
    return {tool.name: tool for tool in tools}


async def discover():
    async with asyncio.timeout(19):
        async with connect() as (session, info):
            tools = await list_tools(session)
            LAST.update(state="connected", tools=len(tools))
            return info.serverInfo.name, info.protocolVersion, tools


def public_pdf_url(value):
    if not isinstance(value, str) or len(value) > 900:
        return None
    try:
        parsed = urlsplit(value)
        if (parsed.scheme == "https" and parsed.hostname in PUBLIC_PDF_HOSTS and parsed.port in (None, 443)
                and not parsed.username and not parsed.password and not parsed.query and not parsed.fragment
                and parsed.path.lower().endswith(".pdf")):
            return value
    except ValueError:
        pass
    return None


def _payload(result):
    if result.isError:
        raise ValueError("MCP 工具返回错误")
    bodies = [result.structuredContent] if result.structuredContent else [
        item.text for item in result.content if item.type == "text"
    ]
    token, _ = settings()
    for body in bodies:
        if token and token in (body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)):
            raise ValueError("iFinD 返回未通过安全检查")
        try:
            envelope = json.loads(body) if isinstance(body, str) else body
        except ValueError:
            continue
        # Live search_notice returns a JSON envelope with a second JSON string in data.
        if isinstance(envelope, dict) and "code" in envelope:
            if envelope["code"] != 1:
                raise ValueError("iFinD 返回业务错误")
            value = envelope.get("data")
            if isinstance(value, str):
                try:
                    return json.loads(value)
                except ValueError:
                    return value
            return value
        if isinstance(envelope, (dict, list)):
            return envelope
    raise ValueError("iFinD 返回未识别的结构")


def _notice_rows(payload, security, year, arguments):
    name, code = security["name"], security["thscode"].split(".")[0]
    year_marker = f"{year}年年度报告"
    rows, seen = [], set()
    for row in payload[:12] if isinstance(payload, list) else []:
        if not isinstance(row, dict):
            continue
        title, excerpt, published = (row.get(k) for k in ("公告标题", "公告片段内容", "日期"))
        if not all(isinstance(v, str) and v.strip() for v in (title, excerpt, published)):
            continue
        normalized = re.sub(r"\s+", "", title)
        if (name not in normalized and code not in normalized or year_marker not in normalized
                or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", published)
                or not arguments["time_start"] <= published <= arguments["time_end"]):
            continue
        fingerprint = re.sub(r"\s+", "", excerpt)
        if fingerprint in seen:
            continue
        seen.add(fingerprint)
        link = next((url for key, val in row.items() if re.search(r"链接|附件|url", key, re.I)
                     and (url := public_pdf_url(val))), None)
        abstract = "摘要" in normalized.split(year_marker, 1)[1]
        rows.append({"title": title[:175], "quote": excerpt.strip()[:620], "period": year, "publication_date": published,
                     "summary": abstract, "url": link, "document": f"{security['thscode']}:{year}:annual-report"})
    return rows


def _indicator_rows(payload, security, years, metrics):
    if not isinstance(payload, (str, dict, list)):
        return []
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, indent=2)
    matches = {"adjusted_profit": r"扣非|扣除非经常性损益", "nonrecurring": r"非经常性损益",
               "valuation": r"市盈率|市净率|PE\b|PB\b"}
    if (len(text) > 12000 or not (security["thscode"].split(".")[0] in text or security["name"] in text)
            or not all(re.search(rf"{year}(?:年\s*(?:度|报|末)|[-/]?12[-/]?31)", text) for year in years)):
        return []
    # Tool discovery declares no numeric response schema. Keep provider fields for inspection only.
    if len(text) > 1800:
        return []
    return [{"title": "iFinD 指标返回", "quote": text, "periods": list(years), "metric": metric}
            for metric in metrics if re.search(matches[metric], text, re.I)]


def _news_rows(payload, security, arguments):
    rows = []
    for row in payload[:8] if isinstance(payload, list) else []:
        if not isinstance(row, dict):
            continue
        # News responses have no declared output schema. Only identifiable title/text/date records are eligible.
        title = next((row.get(k) for k in ("新闻标题", "标题", "title") if isinstance(row.get(k), str)), "")
        excerpt = next((row.get(k) for k in ("新闻片段内容", "片段内容", "摘要", "content") if isinstance(row.get(k), str)), "")
        published = next((row.get(k) for k in ("日期", "发布日期", "date") if isinstance(row.get(k), str)), "")[:10]
        if title and excerpt and security["name"] in title and arguments["time_start"] <= published <= arguments["time_end"]:
            rows.append({"title": title[:175], "quote": excerpt[:480], "publication_date": published})
    return rows


def tasks(security, years, questions, original_known):
    year, base = years
    entity = f"{security['name']}（{security['thscode']}）"
    metrics = {q["metric"] for q in questions}
    need_notice = bool(metrics.intersection(NOTICE_TERMS)) or (not original_known and bool(
        metrics & {"revenue", "cost", "operating_profit", "parent_profit", "cashflow", "gross_margin", "net_margin", "other"}))
    today = datetime.now(timezone(timedelta(hours=8))).date().isoformat()
    work = []
    if need_notice and f"{year + 1}-01-01" <= today:
        focus = "第三节管理层讨论与分析 主营业务分产品分渠道收入成本 销量价格变动原因" if "attribution" in metrics else "主要会计数据 非经常性损益项目和金额"
        work.append(("search_notice", {"query": f"{entity} {year}年年度报告 {focus}", "size": 4,
                                      "time_start": f"{year + 1}-01-01", "time_end": min(today, f"{year + 1}-12-31")},
                     {q["id"] for q in questions if q["metric"] in NOTICE_TERMS or not original_known}, []))
    needed = sorted(metric for metric in metrics & INDICATORS.keys() if not original_known or metric == "valuation")
    if needed:
        query = f"{entity}，{base}及{year}两个完整财年，" + "、".join(INDICATORS[m] for m in needed)
        query += "。财务数据用合并年报归母口径、人民币元；估值取各年末最后交易日、倍。请保留证券代码、报告期或交易日、字段名称和单位。"
        work.append(("get_security_indicators", {"market": "A股", "query": query},
                     {q["id"] for q in questions if q["metric"] in needed}, needed))
    news_ids = {q["id"] for q in questions if q["metric"] == "other" and re.search(r"新闻|媒体报道|财经资讯", q["title"])}
    if news_ids and f"{year}-01-01" <= today:
        work.append(("search_news", {"query": f"{entity} {year}年度经营变化 公司新闻", "size": 3,
                                    "time_start": f"{year}-01-01", "time_end": min(today, f"{year + 1}-06-30")}, news_ids, []))
    return work[:2]


async def _retrieve(security, years, work):
    from jsonschema import validate

    found = {"state": "error", "calls": [], "notices": [], "indicators": [], "news": [], "issues": []}
    try:
        async with asyncio.timeout(27):
            async with connect() as (session, _):
                tools = await list_tools(session)
                LAST.update(state="connected", tools=len(tools))
                found["state"] = "connected"
                for name, arguments, qids, metrics in work:
                    entry = {"provider": "iFinD MCP", "tool": name, "at": datetime.now(timezone.utc).isoformat(),
                             "params": arguments, "status": "未调用"}
                    found["calls"].append(entry)
                    try:
                        if name not in tools:
                            raise ValueError("工具未开放")
                        validate(arguments, tools[name].inputSchema)
                        data = _payload(await session.call_tool(name, arguments=arguments))
                        if name == "search_notice":
                            channel, rows = "notices", _notice_rows(data, security, years[0], arguments)
                        elif name == "search_news":
                            channel, rows = "news", _news_rows(data, security, arguments)
                        else:
                            channel, rows = "indicators", _indicator_rows(data, security, years, metrics)
                        found[channel].extend({**row, "tool": name, "qids": qids, "at": entry["at"]} for row in rows)
                        entry.update(status="成功" if rows else "无可核对结果", count=len(rows))
                    except Exception:
                        entry["status"] = "失败"
                        found["issues"].append(f"iFinD {name} 查询失败，继续使用其他已取得的数据来源。")
    except Exception:
        if found["state"] != "connected":
            LAST.update(state="error", tools=0)
        found["issues"].append("iFinD 连接、发现或查询超时，继续使用扶摇和已有材料。")
        for call in found["calls"]:
            if call["status"] == "未调用":
                call["status"] = "超时"
    return found


def supplement(security, years, work):
    return asyncio.run(_retrieve(security, years, work))
