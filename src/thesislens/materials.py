"""Extract short, page-addressable excerpts from annual report PDFs."""

import io
import re
from decimal import Decimal
from hashlib import sha256

import requests
from pypdf import PdfReader

from .client import PROJECT_ROOT
from .ifind import public_pdf_url


DEMO_URL = "https://big5.sse.com.cn/site/cht/www.sse.com.cn/disclosure/listedinfo/announcement/c/new/2026-04-17/600519_20260417_9QS4.pdf"
DEMO_NAME = "贵州茅台2025年年度报告.pdf"
DEMO_CACHE = PROJECT_ROOT / "artifacts" / "maotai-2025-annual.pdf"
DEMO_SHA256 = "474905deeaf0f875fc0a1b097a626c0c7852c427faadc5d7fc7816cbf45ea288"
KNOWN_REPORTS = {("600519.SH", 2025): {
    "file": DEMO_NAME, "url": DEMO_URL, "provider": "上交所公开披露", "publication_date": "2026-04-17",
    "aliases": ["贵州茅台", "茅台", "600519", "600519.SH"],
}}
MAX_PDF = 20 * 1024 * 1024
ROWS = {
    "revenue": "营业收入",
    "parent_profit": "归属于上市公司股东的净利润",
    "adjusted_profit": "归属于上市公司股东的扣除非经常性损益的净利润",
    "cashflow": "经营活动产生的现金流量净额",
}
AMOUNT = r"[+-]?\d{1,3}(?:,\d{3})*\.\d{2}(?!\d)|[+-]?\d+\.\d{2}(?!\d)"


def load_demo():
    if DEMO_CACHE.is_file() and DEMO_CACHE.stat().st_size <= MAX_PDF:
        cached = DEMO_CACHE.read_bytes()
        if sha256(cached).hexdigest() == DEMO_SHA256:
            return cached
    content = load_public_report(DEMO_URL)
    if sha256(content).hexdigest() != DEMO_SHA256:
        raise ValueError("公开年报文件版本已变化，请核对上交所披露后手动上传")
    return content


def load_public_report(url):
    if not public_pdf_url(url):
        raise ValueError("年报链接未通过官方来源检查")
    content = bytearray()
    with requests.get(url, stream=True, timeout=(4, 12), allow_redirects=False) as response:
        response.raise_for_status()
        if response.status_code != 200:
            raise ValueError("年报下载地址未直接提供文件")
        for chunk in response.iter_content(chunk_size=65536):
            content.extend(chunk)
            if len(content) > MAX_PDF:
                raise ValueError("公开材料超过大小限制")
    if not content.startswith(b"%PDF-"):
        raise ValueError("公开链接未返回 PDF")
    return bytes(content)


def excerpt(lines, start, width=1):
    return "\n".join(lines[start:start + width])[:360]


def read_report(blob, filename, security, years, demo, *, official=None):
    if not blob or not blob.startswith(b"%PDF-") or len(blob) > MAX_PDF:
        raise ValueError("需要有效的 PDF（不超过 20 MB）")
    pdf = PdfReader(io.BytesIO(blob))
    if pdf.is_encrypted:
        raise ValueError("请上传已解密的 PDF")
    cover = re.sub(r"\s+", "", pdf.pages[0].extract_text() or "")
    covered_year = re.search(r"(20\d{2})年?年度报告", cover)
    issuer = security["thscode"].split(".")[0]
    name = re.sub(r"\s+", "", security["name"])
    if issuer not in cover or (not name or name not in cover):
        raise ValueError("PDF 封面的证券代码和公司简称与所选标的不一致，或封面无法提取文字")
    if not covered_year or int(covered_year[1]) != years[0]:
        raise ValueError("PDF 封面的年度与研究报告期不一致")
    known = KNOWN_REPORTS.get((security["thscode"], years[0])) if demo else official
    result = {"file": filename, "url": known["url"] if known else None, "verified": bool(known), "period": years[0],
              "provider": known["provider"] if known else "用户上传", "publication_date": known["publication_date"] if known else None,
              "metrics": {}, "notes": {}}
    for page_index, page in enumerate(pdf.pages[:32], 1):
        lines = [line.strip() for line in (page.extract_text() or "").splitlines() if line.strip()]
        joined = "".join(re.sub(r"\s+", "", line) for line in lines)
        if "主要会计数据" in joined and "单位：元币种：人民币" in joined and f"{years[0]}年{years[1]}年" in joined:
            for line_index in range(len(lines)):
                for width in (1, 2, 3):
                    clip = excerpt(lines, line_index, width)
                    flat = re.sub(r"\s+", "", clip)
                    for metric, label in ROWS.items():
                        if metric in result["metrics"] or not flat.startswith(label):
                            continue
                        amounts = re.findall(AMOUNT, clip)
                        if len(amounts) >= 2 and not re.search(r"[\u4e00-\u9fff]", flat[len(label):]):
                            result["metrics"][metric] = {"values": [Decimal(v.replace(",", "")) for v in amounts[:2]],
                                                          "page": page_index, "quote": clip}
        if "非经常性损益项目和金额" in joined and f"{years[0]}年金额" in joined:
            for line_index, line in enumerate(lines):
                if line.startswith("合计"):
                    amounts = re.findall(AMOUNT, line)
                    if len(amounts) >= 2:
                        result["metrics"]["nonrecurring"] = {"values": [Decimal(v.replace(",", "")) for v in amounts[:2]],
                                                              "page": page_index, "quote": line[:360]}
                        break
        for line_index, line in enumerate(lines):
            key = line.replace(" ", "")
            if "主要是本期公司控股子公司" in key and "经营活动产生的现金流量净额" in key:
                result["notes"].setdefault("cashflow", {"page": page_index, "quote": excerpt(lines, line_index, 2)})
            if "非主营业务导致利润重大变化的说明" in key:
                result["notes"].setdefault("attribution", {"page": page_index, "quote": excerpt(lines, line_index, 2)})
    if result["metrics"].get("nonrecurring") and result["metrics"].get("parent_profit") and result["metrics"].get("adjusted_profit"):
        metrics = result["metrics"]
        if [a - b for a, b in zip(metrics["parent_profit"]["values"], metrics["adjusted_profit"]["values"])] != metrics["nonrecurring"]["values"]:
            del metrics["nonrecurring"]
    elif result["metrics"].get("nonrecurring"):
        # Nonrecurring tables vary in column order and comparison period; require independent reconciliation.
        del result["metrics"]["nonrecurring"]
    if not result["metrics"] and not result["notes"]:
        raise ValueError("未提取到可定位的文字或同口径年度表格。PDF 扫描件暂无 OCR 支持")
    return result
