from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from thesislens.client import (  # noqa: E402
    ApiResult,
    BusinessError,
    FuyaoClient,
    FuyaoError,
    HttpStatusError,
    MissingApiKey,
    RateLimitError,
    TransportError,
)


COMPANIES = ["贵州茅台", "比亚迪", "美的集团"]
STATEMENTS = ("income-statements", "balance-sheets", "cash-flow-statements")
REPORTS = ("2025-1", "2025-2", "2025-3", "2025-4")
IMPORTANT_FIELDS = {
    "income-statements": (
        "operating_income",
        "operating_costs",
        "operating_profit",
        "parent_holder_net_profit",
        "net_profit_after_nonrecurring",
        "non_recurring_profit",
    ),
    "cash-flow-statements": ("act_cash_flow_net",),
    "indicators": (
        "sale_gross_margin",
        "sale_net_interest_ratio",
        "operating_income_yoy_growth_ratio",
        "operating_profit_yoy_growth_ratio",
        "net_profit_yoy_growth_ratio",
    ),
}


def _items(data: object) -> list[dict]:
    if not isinstance(data, dict):
        return []
    rows = data.get("item", data.get("items", []))
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []


def _stamp() -> str:
    return datetime.now(ZoneInfo("Asia/Shanghai")).isoformat()


def _result_metadata(result: ApiResult, focus_fields: tuple[str, ...] = ()) -> dict:
    data = result.data
    rows = _items(data)
    nested_rows = []
    if rows and all("item" in row for row in rows):
        for group in rows:
            for item in _items(group):
                nested_rows.append(item)
        row_fields = sorted({key for item in nested_rows for key in item})
        report_periods = sorted({str(item.get("fiscal_period")) for item in nested_rows if item.get("fiscal_period") is not None})
        report_years = sorted({item.get("fiscal_year") for item in nested_rows if item.get("fiscal_year") is not None})
        period_metadata = sorted(
            {
                (
                    item.get("fiscal_year"),
                    item.get("fiscal_period"),
                    item.get("period_end_ms"),
                    item.get("report_date_ms"),
                )
                for item in nested_rows
            },
            key=lambda row: (str(row[0]), str(row[1]), str(row[2]), str(row[3])),
        )
        disclosed_count = sum(item.get("report_date_ms") is not None for item in nested_rows)
        period_end_count = sum(item.get("period_end_ms") is not None for item in nested_rows)
        currencies = sorted({str(item.get("currency")) for item in nested_rows if item.get("currency") is not None})
        missing_groups = sum(not _items(group) for group in rows)
        target_groups = len(rows)
        row_count = len(nested_rows)
    else:
        row_fields = sorted({key for item in rows for key in item})
        report_periods = []
        report_years = []
        period_metadata = []
        disclosed_count = 0
        period_end_count = 0
        currencies = sorted({str(item.get("currency")) for item in rows if item.get("currency") is not None})
        missing_groups = 0
        target_groups = 0
        row_count = len(rows)
        nested_rows = rows
    focus_null_counts = {
        field: sum(item.get(field) is None for item in nested_rows if field in item)
        for field in focus_fields
    }
    focus_missing_fields = [field for field in focus_fields if not any(field in item for item in nested_rows)]
    return {
        "source": "https://fuyao.aicubes.cn",
        "request_id": result.request_id,
        "observed_at_utc": result.observed_at,
        "endpoint": result.endpoint,
        "params": result.params,
        "http_status": result.http_status,
        "elapsed_ms": result.elapsed_ms,
        "data_timestamp_ms": data.get("timestamp") if isinstance(data, dict) else None,
        "row_count": row_count,
        "row_fields": row_fields,
        "report_periods": report_periods,
        "report_years": report_years,
        "period_metadata": [
            {
                "fiscal_year": row[0],
                "fiscal_period": row[1],
                "period_end_ms": row[2],
                "report_date_ms": row[3],
            }
            for row in period_metadata
        ],
        "rows_with_disclosure_date": disclosed_count,
        "rows_with_period_end": period_end_count,
        "currencies": currencies,
        "empty_target_groups": missing_groups,
        "target_groups": target_groups,
        "data_empty": result.is_empty,
        "focus_field_null_counts": focus_null_counts,
        "focus_fields_absent_from_rows": focus_missing_fields,
    }


def _indicator_ids(data: object) -> list[str]:
    if not isinstance(data, dict):
        return []
    ids: set[str] = set()
    for ability in data.get("abilities", []):
        if isinstance(ability, dict):
            for indicator in ability.get("indicators", []):
                if isinstance(indicator, dict) and indicator.get("index_id") is not None:
                    ids.add(str(indicator["index_id"]))
    return sorted(ids)


def _classify_error(exc: Exception) -> str:
    if isinstance(exc, MissingApiKey):
        return "BLOCKED"
    if isinstance(exc, RateLimitError):
        return "BLOCKED"
    if isinstance(exc, BusinessError):
        try:
            code = int(exc.code)
        except (TypeError, ValueError):
            code = -1
        if code in (2001, 2003, 4001):
            return "BLOCKED"
        if code >= 5000:
            return "PARTIAL"
    if isinstance(exc, TransportError):
        return "PARTIAL"
    if isinstance(exc, (HttpStatusError, FuyaoError)):
        return "PARTIAL" if isinstance(exc, (HttpStatusError,)) and exc.status_code >= 500 else "FAIL"
    return "FAIL"


def main() -> int:
    client = FuyaoClient()
    checks: list[dict] = []
    calls: list[dict] = []
    symbols: dict[str, str] = {}

    def check(name: str, operation, verifier=None, focus_fields: tuple[str, ...] = ()) -> ApiResult | None:
        entry = {"check": name, "status": "BLOCKED", "checked_at": _stamp()}
        try:
            result = operation()
            metadata = _result_metadata(result, focus_fields)
            if verifier:
                outcome = verifier(result)
                entry.update(outcome)
            else:
                entry["status"] = "PASS"
            entry["evidence"] = metadata
            calls.append(metadata)
            print(f"{entry['status']:7} {name} request_id={result.request_id or 'none'} rows={metadata['row_count']}")
            return result
        except Exception as exc:  # Each capability is reported separately; one failure does not stop the run.
            entry["status"] = _classify_error(exc)
            entry["error_type"] = type(exc).__name__
            entry["error"] = str(exc)[:240]
            entry["request_id"] = getattr(exc, "request_id", None)
            if hasattr(client, "last_request"):
                entry["request"] = client.last_request
            if isinstance(exc, RateLimitError) and exc.retry_after is not None:
                entry["retry_after"] = exc.retry_after
            print(f"{entry['status']:7} {name} {entry['error_type']}: {entry['error']}")
            return None
        finally:
            checks.append(entry)
            time.sleep(0.2)

    if not client.credential_configured:
        for item in (
            "P0_SYMBOL_SEARCH",
            "P0_PRICE_SNAPSHOT",
            "P0_INCOME_STATEMENT",
            "P0_BALANCE_SHEET",
            "P0_CASH_FLOW_STATEMENT",
            "P0_FINANCIAL_INDICATORS",
            "P1_HISTORICAL_PRICES",
            "P1_LATEST_VALUATION_SNAPSHOT",
            "P1_INDUSTRY_BOARDS",
            "P1_NEWS_FLASH",
        ):
            check(item, lambda: (_ for _ in ()).throw(MissingApiKey("No API key configured")))
    else:
        for name in COMPANIES:
            def verify_symbol(result: ApiResult, name=name):
                matches = [item for item in _items(result.data) if item.get("name") == name and item.get("asset_type") == "a-share"]
                if len(matches) == 1 and isinstance(matches[0].get("thscode"), str):
                    return {"status": "PASS", "resolved_symbol": matches[0]["thscode"]}
                if len(matches) > 1:
                    return {"status": "PARTIAL", "reason": "More than one exact A-share name result; do not select by guess."}
                return {"status": "FAIL", "reason": "No exact A-share name result returned."}

            result = check(f"P0_SYMBOL_SEARCH:{name}", lambda name=name: client.search_tickers(name, limit=10), verify_symbol)
            if result and checks[-1].get("status") == "PASS":
                symbols[name] = checks[-1]["resolved_symbol"]

        if symbols:
            codes = list(symbols.values())

            def coverage(result: ApiResult):
                rows = _items(result.data)
                seen = {row.get("thscode") for row in rows}
                return {
                    "status": "PASS" if set(codes).issubset(seen) else "PARTIAL",
                    "returned_symbols": sorted(str(code) for code in seen if code is not None),
                }

            check("P0_PRICE_SNAPSHOT", lambda: client.price_snapshot(codes), coverage)

            for statement in STATEMENTS:
                focus_fields = IMPORTANT_FIELDS.get(statement, ())

                def verify_statement(result: ApiResult, focus_fields=focus_fields):
                    groups = _items(result.data)
                    row_count = sum(len(_items(group)) for group in groups)
                    missing_codes = sorted(set(codes) - {group.get("thscode") for group in groups})
                    missing_fields = [field for field in focus_fields if not any(field in row for group in groups for row in _items(group))]
                    status = "PASS" if groups and row_count and not missing_codes and not missing_fields else "PARTIAL"
                    return {"status": status, "missing_symbols": missing_codes, "important_fields_unavailable": missing_fields}

                check(
                    f"P0_{statement.upper().replace('-', '_')}",
                    lambda statement=statement: client.financial_statements(statement, codes, period="quarterly", limit=8),
                    verify_statement,
                    focus_fields,
                )

            for name, code in symbols.items():
                for report in REPORTS:
                    def verify_indicators(result: ApiResult):
                        ids = _indicator_ids(result.data)
                        required = {"sale_gross_margin", "sale_net_interest_ratio", "operating_income_yoy_growth_ratio", "net_profit_yoy_growth_ratio"}
                        return {"status": "PASS" if required.issubset(set(ids)) else "PARTIAL", "missing_indicator_ids": sorted(required - set(ids))}

                    result = check(
                        f"P0_FINANCIAL_INDICATORS:{name}:{report}",
                        lambda code=code, report=report: client.financial_indicators(code, report),
                        verify_indicators,
                    )
                    if result:
                        ids = _indicator_ids(result.data)
                        checks[-1]["indicator_ids"] = ids
                        value_nulls = 0
                        value_count = 0
                        if isinstance(result.data, dict):
                            for ability in result.data.get("abilities", []):
                                if isinstance(ability, dict):
                                    for metric in ability.get("indicators", []):
                                        if isinstance(metric, dict):
                                            value_count += 1
                                            value_nulls += metric.get("value") is None
                        checks[-1]["indicator_value_count"] = value_count
                        checks[-1]["indicator_null_count"] = value_nulls

            sh_tz = ZoneInfo("Asia/Shanghai")
            now = datetime.now(sh_tz)
            start_ms = int((now - timedelta(days=60)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000)
            end_ms = int(now.replace(hour=23, minute=59, second=59, microsecond=0).timestamp() * 1000)
            for name, code in symbols.items():
                check(f"P1_HISTORICAL_PRICES:{name}", lambda code=code: client.historical_prices(code, start_ms, end_ms))

            check("P1_LATEST_VALUATION_SNAPSHOT", lambda: client.valuation_snapshot(codes))
            check("P1_INDUSTRY_BOARDS", lambda: client.industry_boards(codes, board_type="industry"))
            check("P1_NEWS_FLASH", lambda: client.news_flash_list(tag_id=21103, seq="0"))

    checks.extend(
        [
            {"check": "P0_NOTICE_LIST", "status": "BLOCKED", "reason": "No public notice-list endpoint is present in the official REST index/Skill; no path was guessed."},
            {"check": "P0_NOTICE_DETAIL_CHAIN", "status": "PARTIAL", "reason": "Official /api/news/notice/detail exists but requires a seq; there is no documented notice list to produce a real seq during this run."},
            {"check": "P0_NOTICE_ORIGINAL", "status": "BLOCKED", "reason": "Official developer-tools scope states notice originals/PDF/attachments are not public external capabilities."},
            {"check": "P1_HISTORICAL_VALUATION", "status": "BLOCKED", "reason": "Official valuation contract is a latest snapshot only and explicitly has no historical valuation endpoint."},
        ]
    )

    artifact = {
        "project": "ThesisLens M0",
        "source": "https://fuyao.aicubes.cn/docs/",
        "run_at_asia_shanghai": _stamp(),
        "credential_configured": client.credential_configured,
        "saved_payload_policy": "No raw data rows, financial values, or credentials are stored.",
        "checks": checks,
        "successful_calls": calls,
    }
    out = ROOT / "artifacts" / "m0_evidence.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(artifact, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Evidence metadata: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
