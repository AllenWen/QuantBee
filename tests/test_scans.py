"""商业翻查记录与 A->Z 断点层测试（仅使用 tmp_path 夹具）。"""

import json
from pathlib import Path

from engine import publish, records
from tests.test_records import base_world, write


def _scan_round(round_id="scan-0001", entries=None, next_issuer_id="beta"):
    return {
        "schema_version": "1.0",
        "round_id": round_id,
        "agent": "researcher-1",
        "scanned_on": "2026-12-21",
        "order": "issuer_id_asc",
        "range_start": "alpha",
        "range_end": "alpha",
        "next_issuer_id": next_issuer_id,
        "notes": "首轮翻查",
        "entries": entries or [
            {
                "issuer_id": "alpha",
                "status": "TO_DEEP_DIVE",
                "summary": "高转换成本专精特新设备与维保耗材龙头",
                "why_overlooked": "体量较小且合并口径含研发投入，市场误以为普通机械",
                "how_it_makes_money": "向头部客户销售核心设备并绑定长期耗材维保收费",
                "biggest_risk": "下游资本开支周期放缓及单一客户依赖",
                "scanned_on": "2026-12-21",
                "evidence_refs": [
                    {
                        "title": "alpha 2025年年度报告",
                        "url": "https://www.cninfo.com.cn/new/disclosure/detail?stockCode=000001",
                        "locator": "第三节 经营情况讨论与分析",
                        "disclosed_on": "2026-04-20",
                        "note": "年报原文",
                    }
                ],
            }
        ],
    }


def test_scan_round_submit_and_publish(tmp_path):
    base_world(tmp_path)
    (tmp_path / "scans").mkdir(exist_ok=True)
    write(tmp_path / "issuers" / "beta.json", {
        "issuer_id": "beta",
        "name": "贝塔股份",
        "name_en": None,
        "sector": "化学制品",
        "is_financial_or_reit": False,
        "ir_hosts": ["beta.example.com"],
    })
    doc = _scan_round()
    draft_path = tmp_path / "draft_scan.json"
    write(draft_path, doc)
    assert records.main(["--data-dir", str(tmp_path), "submit-scan", str(draft_path), "--agent", "researcher-1"]) == 0
    assert publish.main(["--data-dir", str(tmp_path)]) == 0

    scans_pub = json.loads((tmp_path / "public" / "scans.json").read_text(encoding="utf-8"))
    assert scans_pub["scanned_count"] == 1
    assert scans_pub["checkpoint"]["next_issuer_id"] == "beta"
    assert len(scans_pub["discoveries"]) == 1
    assert scans_pub["discoveries"][0]["status"] == "TO_DEEP_DIVE"

    alpha_pub = json.loads((tmp_path / "public" / "companies" / "alpha.json").read_text(encoding="utf-8"))
    assert alpha_pub["latest_scan"]["status"] == "TO_DEEP_DIVE"
    assert alpha_pub["research_status"] == "UNRESEARCHED"


def test_scan_rejects_fake_reviewed_and_banned_url_and_missing_deep_dive_fields(tmp_path):
    base_world(tmp_path)
    (tmp_path / "scans").mkdir(exist_ok=True)

    # 1. Fake REVIEWED without Layer C approved report
    fake_rev = _scan_round(round_id="scan-fake", next_issuer_id=None)
    fake_rev["entries"][0]["status"] = "REVIEWED"
    write(tmp_path / "scans" / "scan-fake.json", fake_rev)

    # 2. Banned URL
    banned = _scan_round(round_id="scan-banned", next_issuer_id=None)
    banned["entries"][0]["status"] = "SKIP"
    banned["entries"][0]["evidence_refs"][0]["url"] = "https://xueqiu.com/S/SZ000001"
    write(tmp_path / "scans" / "scan-banned.json", banned)

    # 3. TO_DEEP_DIVE missing required qualitative fields
    incomplete = _scan_round(round_id="scan-incomplete", next_issuer_id=None)
    incomplete["entries"][0]["why_overlooked"] = ""
    write(tmp_path / "scans" / "scan-incomplete.json", incomplete)

    s = records.collect(tmp_path)
    assert "scans/scan-fake.json" in s.rejected
    assert "scans/scan-banned.json" in s.rejected
    assert "scans/scan-incomplete.json" in s.rejected
