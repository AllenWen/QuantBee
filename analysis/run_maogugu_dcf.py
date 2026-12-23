#!/usr/bin/env python3
"""Buffett / Munger / Duan Yongping "毛估估" 10-Year DCF Analysis (qb-build-v1).

Runs genuine unit-economics & physical-ceiling 10-year cash-flow build-ups via
`engine.math_dcf.value_build_company` for 16 deeply researched A/H companies,
using China 10Y CGB yield (1.5033% as of 2026-12-18) as the opportunity-cost
discount rate alongside appropriate terminal PE multiples, plus 5% and 8%
hurdle stress tests.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from engine import math_dcf

CGB_10Y_YIELD = 0.015033  # China 10Y Government Bond yield (CFETS, 2026-12-18)
STRESS_5_RATE = 0.05
STRESS_8_RATE = 0.08

# 16 deeply researched issuers (2025 annual reports + footnote-verified net cash)
CURATED_CASES: list[dict[str, Any]] = [
    {
        "issuer_id": "605305-sh",
        "primary_ticker": "605305.SH",
        "category": "标杆案例 · 细分隐形冠军 (STONE)",
        "terminal_pe": 10.0,
        "true_net_cash_cny": 16.00e8,  # 货币资金10.36亿 + 交易性金融资产(银行理财)~10.7亿 - 短借/租赁负债~1亿 -> 保守取16.0亿(财报纯货币口径10.36亿对照)
        "reported_cash_only_cny": 10.359427e8,
        "net_cash_note": "2025年末货币资金10.36亿 + 交易性金融资产(结构性存款/银行理财)约10.7亿 - 短期借款及租赁负债约1亿 ≈ 20亿，保守计16.0亿（若仅按财报纯货币口径为10.36亿，对应估值差约2.65元/股）",
        "fy2025_summary": "营收18.78亿(+44.6%)，归母净利5.30亿(+68.5%)，扣非5.01亿(+85.8%)，OCF 2.71亿（应收款随海外放量增长），拟10派3.8元。",
        "business_thesis": (
            "风电塔筒高空安全升降设备全球龙头。本质是跟着全球风电装机走的新装设备+已装机存量塔筒维保双轮驱动。\n"
            "• 物理天花板：国内陆风年均约1.38万台(70%份额×8~8.5万/台) + 国内海风1,070台(70%×22万双机) + 国外陆风1万台(份额从35%升至50%×16万) + 国外海风800台(40%×30万)。\n"
            "• 存量维保复利：现有在网存量约18万台，未来10年净增约10万台（年新装1.4万-拆旧0.4万）至28万台；收费维保比例由60%爬坡至71.4%(约20万台)，单台年费由3,800元微升至4,000元，10年后维保年收近8亿。\n"
            "• 高管减持与安全边际核对：此前2024年底大股东/高管在42元附近减持。以国债1.5033%+10x终局PE折现，含理财净现金内在价值约59.85元（纯货币口径57.20元）；42元减持价仅折价约30%（接近市场5%机会成本下的45元合理中枢，高管在接近合理价值时兑现完全符合常识）；而当前股价跌到25.75元（总市值54.7亿），扣掉16亿净现金后主业仅值38.7亿（对应2025扣非净利5.01亿仅7.7倍PE），安全边际高达+57%。"
        ),
        "risk_factors": "海外关税/贸易壁垒压制北美及欧洲出货节奏；风机大型化摊薄单MW所需台数；应收账款周转随海外账期延长；大股东42元历史减持锚点提示高估值区勿追高。",
        "segments": [
            {
                "name": "国内陆风新装(1.38万台×70%×8.0→8.5万)",
                "mode": "unit_economics",
                "market_units": 13800,
                "market_share": 0.70,
                "unit_price": {"start": 80000, "end": 85000},
                "net_margin": 0.26,
                "fcf_conversion": 0.90,
            },
            {
                "name": "国内海风新装(1,070台×70%×22万双机)",
                "mode": "unit_economics",
                "market_units": 1070,
                "market_share": 0.70,
                "unit_price": 220000,
                "net_margin": 0.26,
                "fcf_conversion": 0.90,
            },
            {
                "name": "国外陆风新装(1万台,份额35%→50%×16万)",
                "mode": "unit_economics",
                "market_units": 10000,
                "market_share": {"start": 0.35, "end": 0.50},
                "unit_price": 160000,
                "net_margin": 0.26,
                "fcf_conversion": 0.90,
            },
            {
                "name": "国外海风新装(800台×40%×30万)",
                "mode": "unit_economics",
                "market_units": 800,
                "market_share": 0.40,
                "unit_price": 300000,
                "net_margin": 0.26,
                "fcf_conversion": 0.90,
            },
            {
                "name": "存量塔筒维保改造(18万→28万台)",
                "mode": "installed_base",
                "initial_units": 180000,
                "annual_additions": 14000,
                "annual_retirements": 4000,
                "fee_paying_ratio": {"start": 0.60, "end": 0.714},
                "annual_fee_per_unit": {"start": 3800, "end": 4000},
                "net_margin": 0.26,
                "fcf_conversion": 0.95,
            },
        ],
    },
    {
        "issuer_id": "kweichow-moutai",
        "primary_ticker": "600519.SH",
        "category": "顶级消费垄断 (研究任务 task-0001/0003)",
        "terminal_pe": 16.0,
        "true_net_cash_cny": 1610.0e8,  # 货币资金516.9亿+拆出991亿+定期/存单268.7亿+买入返售88.8亿+债权11.1亿=1876.5亿, 扣财务公司吸收集团存款180.4亿≈1696亿, 乘95%归母≈1610亿
        "reported_cash_only_cny": 516.91e8,
        "net_cash_note": "2025年末合并广义现金储备1,876.51亿（货币516.9亿+拆出资金991.0亿+一年内到期存单268.7亿+买入返售88.8亿+债权11.1亿），剔除财务公司吸收集团成员存款180.38亿并按归母比例折算≈1,610亿（无任何外部有息负债）；若仅看财报“货币资金”会低估1,093亿。",
        "fy2025_summary": "总营收1,720.54亿(-1.2%)，归母净利823.20亿(-4.5%)，毛利率91.18%，CapEx仅31.3亿（占净利3.8%），分红650.3亿(79%)+回购约60亿。",
        "business_thesis": (
            "中国高端社交与礼赠液态黄金。段永平常说买茅台就像拿着一张永续免税牌照。\n"
            "• 物理量价拆解：2025年茅台酒营收1,465亿（约4.68万吨，综合出厂+直营均价~313万/吨），系列酒222.8亿（约3.84万吨，~58万/吨）。受宏观政商需求与批价回归影响，假设2026-2027年经历2年盘整（销量微增、吨价持平），此后随着产能基酒释放（10年后茅台酒销量缓慢升至5.6万吨）叠加i茅台/直营占比维持，出厂均价年复合仅按1.5%极保守温和上移（远低于通胀/历史提价幅度）。\n"
            "• 现金牛本质：年CapEx仅30多亿，净利润几乎92%以上可转化为自由现金流并分红/回购返还股东。\n"
            "• 终局倍数：即便进入完全零增长的成熟消费垄断期，品牌护城河仍配得上16x成熟PE（对应6.25%永久收益率）。"
        ),
        "risk_factors": "高端白酒消费场景受经济周期和商务宴请萎缩冲击；批价下跌压缩渠道囤货需求（金融属性褪去）；财务公司大量资金存放同业/集团成员单位需持续跟踪关联交易透明度。",
        "segments": [
            {
                "name": "茅台酒(基酒放量4.68→5.60万吨,均价313→355万/吨)",
                "mode": "unit_economics",
                "market_units": {"start": 46800, "end": 56000},
                "market_share": 1.0,
                "unit_price": {"start": 3130000, "end": 3550000},
                "net_margin": 0.525,
                "fcf_conversion": 0.92,
            },
            {
                "name": "系列酒(3.84→4.50万吨,均价58→64万/吨)",
                "mode": "unit_economics",
                "market_units": {"start": 38400, "end": 45000},
                "market_share": 1.0,
                "unit_price": {"start": 580000, "end": 640000},
                "net_margin": 0.28,
                "fcf_conversion": 0.90,
            },
        ],
    },
    {
        "issuer_id": "tencent",
        "primary_ticker": "00700.HK",
        "category": "数字基础设施垄断 (研究任务 task-0002/0004)",
        "terminal_pe": 15.0,
        "true_net_cash_cny": 1071.45e8,  # 净现金1071亿(总现金4949亿扣债务), 另有10,358亿上市+非上市股权投资完全不计入DCF作为免费安全垫!
        "reported_cash_only_cny": 1071.45e8,
        "net_cash_note": "2025年末账面净现金1,071.45亿元（总现金4,949亿扣总有息负债）。此外账上还持有上市+非上市股权投资公允价值合计10,358亿元（约等于当前市值的38%），在毛估估DCF中完全按0元保守忽略，仅作额外安全垫！",
        "fy2025_summary": "营收7,517.7亿(+14%)，IFRS归母净利2,248.4亿(+16%)，Non-IFRS净利2,596.3亿(+17%)，CapEx 792亿后自由现金流仍达1,826亿(+18%)；回购800亿港元+派息约486亿港元。",
        "business_thesis": (
            "中国人的数字操作系统（微信13.8亿月活+全球最大游戏生态+企业微信/云/微信支付）。\n"
            "• 三大主业毛估估：\n"
            "  1) 游戏（本土+国际2,416亿）：长青游戏底盘稳固，按年增6%逐步放缓至3%，稳态净利率38%；\n"
            "  2) 营销服务/广告（1,450亿）：视频号加载率+AI精准定向仍在释放，按+11%逐步收敛至+4.5%，净利率38%；\n"
            "  3) 金融科技及企业服务+其他（3,652亿）：支付随消费修复、云与AI提效，按+6%收敛至+4%，但显式扣除每年约800亿级AI/GPU资本开支（令该板块FCF转化率压缩至45%以防虚高自由现金流）。\n"
            "• 回购护城河：以当前349.40港元（约2.72万亿人民币市值），每年回购+分红超1,200亿港元，实质相当于每年帮留存股东注销1.5%以上股本。\n"
            "• 终局倍数：生态不可替代，10年后给15x成熟期PE折现。"
        ),
        "risk_factors": "AI算力资本开支持续高企（2025年792亿）可能拉低边际ROIC；游戏监管与版号节奏；宏观消费疲软拖累微信商业支付费率与广告主预算；大股东Prosus持续慢速减持压制短期估值。",
        "segments": [
            {
                "name": "国内外游戏(2,416亿,+6%→+3%)",
                "mode": "revenue_growth",
                "base_revenue": 2416e8,
                "growth_rates": [0.06, 0.055, 0.05, 0.045, 0.04, 0.04, 0.035, 0.035, 0.03, 0.03],
                "net_margin": 0.37,
                "fcf_conversion": 0.95,
            },
            {
                "name": "营销服务/视频号AI广告(1,450亿,+11%→+4.5%)",
                "mode": "revenue_growth",
                "base_revenue": 1450e8,
                "growth_rates": [0.11, 0.10, 0.09, 0.08, 0.07, 0.065, 0.06, 0.055, 0.05, 0.045],
                "net_margin": 0.37,
                "fcf_conversion": 0.95,
            },
            {
                "name": "金融科技/云及其他(3,652亿,含重AI CapEx拖累)",
                "mode": "revenue_growth",
                "base_revenue": 3652e8,
                "growth_rates": [0.06, 0.055, 0.05, 0.05, 0.045, 0.045, 0.04, 0.04, 0.04, 0.035],
                "net_margin": 0.21,
                "fcf_conversion": 0.55,
            },
        ],
    },
    {
        "issuer_id": "000915-sz",
        "primary_ticker": "000915.SZ",
        "category": "高股息现金牛烟蒂+护城河 (STONE)",
        "terminal_pe": 10.0,
        "true_net_cash_cny": 20.14e8,
        "reported_cash_only_cny": 20.14e8,
        "net_cash_note": "2025年末账面纯货币资金20.14亿元，有息负债为0，占当前44.0亿总市值的45.8%！扣除现金后主业只值23.9亿（不足4.5倍PE）。",
        "fy2025_summary": "营收22.28亿(+4.4%)，归母净利5.35亿(+3.8%)，OCF 12.72亿；分红5.86亿（分红率109.5%）。注意26Q1因渠道去库营收-33.1%、净利-39.4%。",
        "business_thesis": (
            "儿童维生素AD滴剂“伊可新”绝对垄断品牌（占医药收入~79%、毛利率85%、国内儿童AD市占率超65%）。\n"
            "• 物理天花板清醒认知：2025年全国新生儿降至792万人，伊可新0-3岁渗透率已极高，必须正视2026年渠道去库存与出生人口萎缩对“量”的压制！因此毛估估模型中假设伊可新前2年收入回落5%-3%（消化26Q1去库存），随后依靠“0-6岁→0-12岁扩龄”对冲人口下滑，长期维持-1%到0%零增长；同时达因铁/钙/锌/DHA第二梯队按+6%→+2%稳步接力。\n"
            "• 烟蒂+现金奶牛属性：几乎无资本开支，OCF常年大于净利润，公司每年把100%+利润全额派息（年分红约5.5-5.8亿）。即便主业完全不增长，买下它就像以24亿买一个年赚4.5-5亿的永久现金水龙头。"
        ),
        "risk_factors": "2026Q1营收-33%/净利-39%提示渠道库存周期或竞争加剧；新生儿数量跌破800万长期压制0-3岁母婴大盘；大单品依赖度近80%，且国企控股治理需盯住大额现金是否乱投资（目前109%分红表现极佳）。",
        "segments": [
            {
                "name": "伊可新(26Q1去库消化后扩龄对冲出生人口,-5%→0%)",
                "mode": "revenue_growth",
                "base_revenue": 17.6e8,
                "growth_rates": [-0.05, -0.02, 0.0, 0.0, 0.0, 0.0, -0.005, -0.005, -0.01, -0.01],
                "net_margin": 0.27,
                "fcf_conversion": 0.98,
            },
            {
                "name": "达因铁/钙/锌及儿童健康新品(4.7亿,+6%→+2%)",
                "mode": "revenue_growth",
                "base_revenue": 4.7e8,
                "growth_rates": [0.06, 0.05, 0.04, 0.035, 0.03, 0.03, 0.025, 0.02, 0.02, 0.02],
                "net_margin": 0.16,
                "fcf_conversion": 0.95,
            },
        ],
    },
    {
        "issuer_id": "000848-sz",
        "primary_ticker": "000848.SZ",
        "category": "高净现金老品牌+财务公司排雷对照 (STONE)",
        "terminal_pe": 10.0,
        "true_net_cash_cny": 35.13e8,  # 货币资金40.32亿 - 长期借款4.92亿 - 短借0.27亿 ≈ 35.13亿
        "reported_cash_only_cny": 40.32e8,
        "net_cash_note": "2025年末货币资金40.32亿，减去长期借款4.92亿及短期借款0.27亿后实际净现金35.13亿（占81.3亿市值的43%）。但必须高度警惕：40.32亿现金中有31.24亿存放在大股东关联方“万向财务公司”（占总资产58.8%）！",
        "fy2025_summary": "营收31.74亿(-3.5%)，归母净利6.27亿(-5.9%)，OCF 10.12亿(+60.6%)；分红5.10亿+回购2.85亿合计7.95亿（回馈率127%）。",
        "business_thesis": (
            "北方植物蛋白饮料“露露”杏仁露垄断者（占比94.2%，2025销量30.49万吨、华北占比90.3%）。\n"
            "• 物理上限已到：出不了北方舒适区、年轻人接受度偏低，销量连年缓慢阴跌（2025年-7.8%），新推果仁核桃/水系列体量仅1.8亿。按老品牌每年销量微降1%（成本/提价部分对冲，收入每年-0.5%至0%）保守推演，当作“缓慢衰减的永续债券”。\n"
            "• 估值与排雷核心：之所以还值得算账，是因为每年100%+利润通过分红+回购（7.95亿）真金白银派出来，只要万向财务公司的31亿存款不被大股东挪用、持续用分红和回购把现金抽回股东口袋，81亿市值扣掉35亿净现金后仅46亿买年赚5.5-6亿现金奶牛；但若考虑财务公司资金风险，安全边际要求必须打对折！"
        ),
        "risk_factors": "重大风险提示：31.24亿货币资金集中存放于关联方万向财务公司且同时新增长期借款至4.92亿（存贷双高苗头）；核心单品杏仁露销量同比下滑7.8%，品牌老化明显。",
        "segments": [
            {
                "name": "杏仁露主业(30.5万吨慢衰减,-1%→0%)",
                "mode": "unit_economics",
                "market_units": {"start": 300000, "end": 275000},
                "market_share": 1.0,
                "unit_price": {"start": 9800, "end": 10300},
                "net_margin": 0.20,
                "fcf_conversion": 0.98,
            },
            {
                "name": "果仁核桃及水系列新品(1.85亿,+4%→+1%)",
                "mode": "revenue_growth",
                "base_revenue": 1.85e8,
                "growth_rates": [0.04, 0.035, 0.03, 0.025, 0.02, 0.02, 0.015, 0.015, 0.01, 0.01],
                "net_margin": 0.10,
                "fcf_conversion": 0.90,
            },
        ],
    },
    {
        "issuer_id": "603444-sh",
        "primary_ticker": "603444.SH",
        "category": "脉冲型研发游戏 (STONE · 严防把高峰当稳态)",
        "terminal_pe": 10.0,
        "true_net_cash_cny": 52.00e8,  # 货币资金43.90亿 + 交易性金融资产理财8.78亿 ≈ 52.68亿, 几乎无有息负债
        "reported_cash_only_cny": 43.90e8,
        "net_cash_note": "2025年末货币资金43.90亿 + 银行理财8.78亿（有息负债可忽略）≈ 52.0亿净现金（占236亿市值的22%）。",
        "fy2025_summary": "营收62.05亿(+67.9%)，归母净利17.94亿(+89.8%)，OCF 27.96亿；分红14.06亿(78.4%)。《杖剑传说》《问剑长生》等爆款驱动脉冲高增，但《问道手游》流水-6.6%。",
        "business_thesis": (
            "典型的“长青老IP+爆款脉冲新游”A股精品游戏公司。段永平/巴菲特式毛估估最忌讳把产品爆发年的17.9亿净利当成未来10年起点直接外推！\n"
            "• 常态化拆解：1) 《问道》端手游长青基本盘约19亿流水，按每年-3%自然缓坡下滑，净利率30%；2) 新游管线（含《一念逍遥》《杖剑传说》《问剑长生》及后续储备）2025年处于43亿流水高峰，保守按中周期稳态28亿起步（而非43亿！），年增速0%~+2%，净利率22%。这样算出的常态化利润基数是~11.8亿，而不是17.9亿！\n"
            "• 高分红纪律：老板卢竑岩极克制，常年分红率75%-80%+且不盲目烧钱买量，10年积累现金极丰厚。"
        ),
        "risk_factors": "爆款新游生命周期往往仅1-2年，若后续储备青黄不接，净利润随时从18亿回落至9-10亿；核心现金牛《问道》已运营多年呈缓慢自然下滑态势。",
        "segments": [
            {
                "name": "问道端手游长青基本盘(19亿,-3%/年自然衰减)",
                "mode": "revenue_growth",
                "base_revenue": 19.0e8,
                "growth_rates": [-0.03] * 10,
                "net_margin": 0.30,
                "fcf_conversion": 0.98,
            },
            {
                "name": "新游矩阵中周期稳态(自43亿脉冲折算28亿起步,+2%→0%)",
                "mode": "revenue_growth",
                "base_revenue": 28.0e8,
                "growth_rates": [0.02, 0.02, 0.015, 0.015, 0.01, 0.01, 0.005, 0.005, 0.0, 0.0],
                "net_margin": 0.22,
                "fcf_conversion": 0.95,
            },
        ],
    },
    {
        "issuer_id": "600660-sh",
        "primary_ticker": "600660.SH",
        "category": "全球制造业单品垄断 · A+H同权对比 (GIANT)",
        "terminal_pe": 12.0,
        "true_net_cash_cny": 29.00e8,  # 货币资金192.41亿 - (短借76.10亿 + 一年内到期52.32亿 + 超短融5亿 + 长借~30亿) ≈ 29亿
        "reported_cash_only_cny": 192.74e8,
        "net_cash_note": "2025年末货币资金192.41亿，但有息负债合计约163亿（短借76.1亿+一年内到期非流动负债52.3亿+长借约30亿+超短融5亿），实际净现金约29亿，远低于表面货币资金192亿！",
        "fy2025_summary": "营收457.87亿(+16.7%)，归母净利93.12亿(+24.2%)，OCF 120.55亿，CapEx高达61.64亿（2026预算77.3亿），分红54.8亿(58.9%)。",
        "business_thesis": (
            "全球汽车玻璃绝对第一（2025年产量约1.69亿平米，全球市占率35%+，远超圣戈班/旭硝子/板硝子）。\n"
            "• 量价双升逻辑：1) 全球汽车年销量~9,000万辆波动不大，但福耀凭借对手扩产意愿低持续抢份额（10年从1.69亿平米增至2.20亿平米）；2) 新能源车天幕玻璃、HUD、隔热镀膜/调光玻璃带动单车玻璃面积和单平米ASP从248元稳步提升至305元。\n"
            "• 重资产资本开支扣减（关键！）：汽车玻璃不是软件，每年需60-77亿资本开支建安徽/福建/美国新厂，因此不能把93亿净利润全当自由现金流，FCF转化率保守按70%计算，10年后产能扩张放缓可逐步升至82%。"
        ),
        "risk_factors": "重资本开支周期（2026年CapEx计划77.3亿）压制短期自由现金流，折旧上行；纯碱/天然气成本波动及欧美贸易关税风险。",
        "segments": [
            {
                "name": "全球汽车玻璃(1.69→2.20亿㎡,ASP 248→305元/㎡)",
                "mode": "unit_economics",
                "market_units": {"start": 169000000, "end": 220000000},
                "market_share": 1.0,
                "unit_price": {"start": 248, "end": 305},
                "net_margin": 0.205,
                "fcf_conversion": {"start": 0.68, "end": 0.82},
            },
            {
                "name": "汽车饰件SAM及其他(39亿,+6%→+3%)",
                "mode": "revenue_growth",
                "base_revenue": 39.0e8,
                "growth_rates": [0.06, 0.055, 0.05, 0.045, 0.04, 0.04, 0.035, 0.035, 0.03, 0.03],
                "net_margin": 0.14,
                "fcf_conversion": 0.75,
            },
        ],
    },
    {
        "issuer_id": "000333-sz",
        "primary_ticker": "000333.SZ",
        "category": "全球白电霸主 · A+H同权对比 (GIANT)",
        "terminal_pe": 12.0,
        "true_net_cash_cny": 1200.0e8,  # 货币资金852.5亿+交易性金融资产234亿+一年内到期非流动资产(大额存单/理财)约1000亿-银行有息债务~610亿≈1470亿, 保守取1200亿
        "reported_cash_only_cny": 852.47e8,
        "net_cash_note": "2025年将部分定期存款到期转入大额存单/理财（一年内到期非流动资产增超千亿），叠加货币资金852.5亿与交易性金融资产234亿，扣除约610亿银行有息负债后，广义真实净现金约1,400亿+，保守取1,200亿。",
        "fy2025_summary": "总营收4,585.0亿(+12.1%)，归母净利439.45亿(+14.0%)，OCF 533.46亿(-11.8%需关注渠道打款减弱)；分红324亿+回购116亿=100%派回股东，再推65-130亿新回购。",
        "business_thesis": (
            "国内白电效率天花板+海外OBM自主品牌+B端工业技术/楼宇科技第二曲线。\n"
            "• 冷静拆解增速：2025年12%收入增长中含Clivet/ARBONIA/TEKA等海外并表贡献，且2025年合同负债微降22.6亿、OCF同比-11.8%，反映国内以旧换新退坡后内需承压。因此未来10年不能外推12%，智能家居2,999亿按+3.5%收敛至+2%（海内外存量替换+OBM缓慢提份额），B端1,228亿按+7%收敛至+3.5%。\n"
            "• 治理加分项：方洪波团队执行100%股东回报（分红+注销式回购），把现金牛利润实打实交给股东。"
        ),
        "risk_factors": "2025年OCF(-11.8%)与利润(+14%)短暂背离；海外泰国/巴西/埃及/墨西哥多点建厂带来重资产折旧风险；铜铝大宗涨价压缩白电毛利。",
        "segments": [
            {
                "name": "智能家居家电(2,999亿,+3.5%→+2%)",
                "mode": "revenue_growth",
                "base_revenue": 2999.0e8,
                "growth_rates": [0.035, 0.035, 0.03, 0.03, 0.025, 0.025, 0.02, 0.02, 0.02, 0.02],
                "net_margin": 0.108,
                "fcf_conversion": 0.90,
            },
            {
                "name": "商业及工业解决方案B2B(1,228亿,+7%→+3.5%)",
                "mode": "revenue_growth",
                "base_revenue": 1228.0e8,
                "growth_rates": [0.07, 0.065, 0.06, 0.055, 0.05, 0.045, 0.04, 0.04, 0.035, 0.035],
                "net_margin": 0.082,
                "fcf_conversion": 0.82,
            },
            {
                "name": "其他业务(358亿,+2%)",
                "mode": "revenue_growth",
                "base_revenue": 358.0e8,
                "growth_rates": [0.02] * 10,
                "net_margin": 0.05,
                "fcf_conversion": 0.85,
            },
        ],
    },
    {
        "issuer_id": "603288-sh",
        "primary_ticker": "603288.SH",
        "category": "调味品现金印钞机 · A+H对比 (GIANT)",
        "terminal_pe": 15.0,
        "true_net_cash_cny": 344.9e8,  # 货币资金246.04亿 + 理财101.05亿 - 有息负债2.2亿 = 344.9亿
        "reported_cash_only_cny": 246.04e8,
        "net_cash_note": "2025年末货币资金246.04亿 + 低风险理财产品101.05亿 - 有息负债仅2.2亿 = 真实净现金344.9亿（占H股市值约25%）。",
        "fy2025_summary": "营收288.73亿(+7.3%)，归母净利70.38亿(+11.0%)，OCF 77.46亿；酱油149.3亿(毛利率48.7%)，蚝油48.7亿；分红79.5亿(113%)且承诺2025-27分红率≥80%。",
        "business_thesis": (
            "中国调味品第一品牌（酱油全国40%份额+百万级餐饮/家庭终端网络），几乎无需资本开支的商业机器。\n"
            "• 量价天井：中国人口见顶+餐饮弱复苏，酱油总销量增长有限，主要靠零添加/有机等结构升级及海外/复调渗透。假设酱油未来10年仅按+4%逐步降至+2%，蚝油及调味酱/复调按+5.5%降至+3%，全盘10年复合收入约+3.8%，稳态净利率维持24.5%。\n"
            "• A+H折价亮点：同一家海天，A股2,063亿市值溢价明显，而港股(03288.HK)仅1,401亿人民币市值（扣345亿净现金后主业仅1,056亿，对应70亿净利仅15x PE，且享有5.6%以上股息率）。"
        ),
        "risk_factors": "大豆/白糖等农产品价格周期性上涨；中炬高新/千禾等细分竞品冲击；若A股估值偏高则缺乏足够安全边际，必须等好价格或选H股。",
        "segments": [
            {
                "name": "酱油基本盘(149.3亿,+4%→+2%)",
                "mode": "revenue_growth",
                "base_revenue": 149.34e8,
                "growth_rates": [0.04, 0.04, 0.035, 0.035, 0.03, 0.03, 0.025, 0.025, 0.02, 0.02],
                "net_margin": 0.27,
                "fcf_conversion": 0.98,
            },
            {
                "name": "蚝油/酱类/醋及复调(139.4亿,+5.5%→+3%)",
                "mode": "revenue_growth",
                "base_revenue": 139.39e8,
                "growth_rates": [0.055, 0.05, 0.045, 0.045, 0.04, 0.04, 0.035, 0.035, 0.03, 0.03],
                "net_margin": 0.22,
                "fcf_conversion": 0.95,
            },
        ],
    },
    {
        "issuer_id": "603195-sh",
        "primary_ticker": "603195.SH",
        "category": "民用电工隐形垄断 · 理财现金重估",
        "terminal_pe": 10.0,
        "true_net_cash_cny": 152.00e8,  # 货币资金+交易性金融资产合计>160亿 - 有息负债<8亿 ≈ 152亿
        "reported_cash_only_cny": 41.67e8,
        "net_cash_note": "重要报表纠正！AkShare纯货币资金仅抓取41.67亿（其中34.46亿受限/大额存单），而2025年报披露货币资金及交易性金融资产（银行理财）合计超160亿，有息负债不足8亿，真实净现金家底超152亿（占762亿市值20%）！",
        "fy2025_summary": "营收160.26亿(-4.8%)，归母净利40.71亿(-4.7%)，OCF 47.44亿；电连接70.8亿(-7.9%)、智能电工照明81.0亿(-2.8%)、新能源8.2亿(+5.7%)；分红+回购36.85亿(90.5%)；26Q1营收+3.5%、净利+8.6%回暖。",
        "business_thesis": (
            "中国五金店与电商插座/墙壁开关的绝对标准品（百万个线下五金网点深度绑定+天猫市占第一，净利率高达25.4%）。\n"
            "• 地产后周期压制与对冲：受新房竣工减少影响，2025年墙开及插座短暂负增长(-4.8%)，但26Q1已重回正增长。毛估估不奢望高增长，电连接与智能电工仅按0%→+2%极低速存量翻新计算，新能源充电桩/海外按+10%→+4%温和贡献。\n"
            "• 真实赔率：762亿市值扣掉152亿真实净现金后，主业仅值610亿（对应40.7亿净利约15x PE，且90%分红回购提供4.8%股东回报），属于高质量但需耐心等更好买点（或国债低利率下合理偏低估）。"
        ),
        "risk_factors": "地产竣工持续下行拖累装修前装墙开需求；新能源充电桩竞争激烈毛利率低于传统插座；若只看41.7亿货币资金表面数字会低估110亿家底。",
        "segments": [
            {
                "name": "电连接/转换器(70.8亿,0%→+1.5%)",
                "mode": "revenue_growth",
                "base_revenue": 70.77e8,
                "growth_rates": [0.01, 0.015, 0.015, 0.02, 0.02, 0.02, 0.015, 0.015, 0.01, 0.01],
                "net_margin": 0.27,
                "fcf_conversion": 0.95,
            },
            {
                "name": "智能电工照明(81.0亿,+1%→+2%)",
                "mode": "revenue_growth",
                "base_revenue": 80.98e8,
                "growth_rates": [0.015, 0.02, 0.02, 0.025, 0.025, 0.02, 0.02, 0.015, 0.015, 0.015],
                "net_margin": 0.25,
                "fcf_conversion": 0.95,
            },
            {
                "name": "新能源充电桩及储能(8.2亿,+12%→+4%)",
                "mode": "revenue_growth",
                "base_revenue": 8.22e8,
                "growth_rates": [0.12, 0.10, 0.09, 0.08, 0.07, 0.06, 0.05, 0.05, 0.04, 0.04],
                "net_margin": 0.13,
                "fcf_conversion": 0.85,
            },
        ],
    },
    {
        "issuer_id": "000423-sz",
        "primary_ticker": "000423.SZ",
        "category": "高毛利品牌中药滋补垄断",
        "terminal_pe": 12.0,
        "true_net_cash_cny": 52.67e8,
        "reported_cash_only_cny": 52.67e8,
        "net_cash_note": "2025年末账面纯货币资金52.67亿，无有息负债，占339.7亿市值15.5%。",
        "fy2025_summary": "营收67.00亿(+13.2%)，归母净利17.39亿(+11.7%)，OCF 22.89亿；阿胶及系列61.98亿(+11.8%)；分红+回购18.19亿(104.6%)。",
        "business_thesis": (
            "华润赋能完成去渠道泡沫后的“东阿阿胶”正处于最舒服的轻资产现金流阶段（毛利率73.5%、净利率26%、104%分红回购）。\n"
            "• 物理约束：驴皮原材料供给全球稀缺决定了销量不可能爆发，过去5年修复主要靠去库存+小包装/桃花姬/复方阿胶浆拓展OTC消费人群。未来10年按+5%逐步回落至+2.5%温和增长，对应10年后年赚约25亿。\n"
            "• 在国债1.5%背景下，当前340亿市值（扣52.7亿现金后主业287亿，约16.5x PE）具备稳健的长期复利空间。"
        ),
        "risk_factors": "历史上曾发生“囤货提价→渠道爆雷”的深刻教训，需持续盯防应收账款和存货周转天数；年轻群体对传统滋补品的渗透持续性。",
        "segments": [
            {
                "name": "阿胶及系列主业(62.0亿,+5.5%→+2.5%)",
                "mode": "revenue_growth",
                "base_revenue": 61.98e8,
                "growth_rates": [0.055, 0.05, 0.045, 0.04, 0.035, 0.035, 0.03, 0.03, 0.025, 0.025],
                "net_margin": 0.27,
                "fcf_conversion": 0.98,
            },
            {
                "name": "皇家围场等新滋补/药品(5.0亿,+8%→+3%)",
                "mode": "revenue_growth",
                "base_revenue": 5.02e8,
                "growth_rates": [0.08, 0.07, 0.06, 0.05, 0.05, 0.04, 0.04, 0.03, 0.03, 0.03],
                "net_margin": 0.14,
                "fcf_conversion": 0.90,
            },
        ],
    },
    {
        "issuer_id": "300750-sz",
        "primary_ticker": "300750.SZ",
        "category": "全球动力+储能霸主 · A+H对比 (GIANT)",
        "terminal_pe": 12.0,
        "true_net_cash_cny": 2980.0e8,  # 货币资金3335.13亿 + 理财589.94亿 = 3925亿 - 有息负债(短借129+长借782+应付债34=945亿) = 2980亿
        "reported_cash_only_cny": 3335.13e8,
        "net_cash_note": "2025年末货币资金3,335.13亿 + 银行理财589.94亿 = 3,925亿广义现金，扣除短借129亿+长借782亿+应付债券34亿（合计约945亿有息负债）后，真实净现金达2,980亿元（含2025年H股IPO募资410亿港元）。",
        "fy2025_summary": "营收4,237.02亿(+17.0%)，归母净利722.01亿(+42.3%)，OCF 1,332.2亿(+37.4%)；总销量661GWh(+39.2%，动力39.2%份额+储能30.4%份额)；分红+回购404.9亿(56.1%)。",
        "business_thesis": (
            "用单位GWh物理量价看宁德，不要被单年42%净利增速冲昏头脑！\n"
            "• 物理量价拆解：2025年出货661GWh（动力541+储能121），折合综合单价约0.64元/Wh、单位净利润约0.109元/Wh。随着全球电动车渗透与风光大储爆发，10年内年出货量有望从661GWh攀升至1,200GWh；但电池本质是标准化工业品，随着规模效应与二三线竞争，假设单价从0.64元/Wh逐步下移至0.50元/Wh、净利率从16.5%温和回落至14.5%（单位净利降至约0.072元/Wh），依然可创造年860亿+稳态净利。\n"
            "• 资本开支折扣：海外（匈牙利/德国/印尼等）重资产建厂导致FCF/NI取85%。扣掉2,980亿巨额净现金后，A股208.80元（市值9,662亿）主业仅6,680亿（不足10倍PE），而港股306港元溢价约25%需注意跨市场价差。"
        ),
        "risk_factors": "美国IRA及欧洲本土化关税壁垒；固态电池等下一代路线技术迭代风险；车企自研电芯与二三线产能过剩引发价格战；重资本开支周期压制自由现金流。",
        "segments": [
            {
                "name": "全球动力及储能电池(661→1200GWh,单价0.64→0.50元/Wh)",
                "mode": "unit_economics",
                "market_units": {"start": 661e9, "end": 1200e9},
                "market_share": 1.0,
                "unit_price": {"start": 0.64, "end": 0.50},
                "net_margin": {"start": 0.165, "end": 0.145},
                "fcf_conversion": 0.85,
            },
        ],
    },
    {
        "issuer_id": "605499-sh",
        "primary_ticker": "605499.SH",
        "category": "高成长功能饮料 · 净现金与负债纠偏",
        "terminal_pe": 14.0,
        "true_net_cash_cny": 53.38e8,  # 货币资金56.80亿 + 交易性金融资产63.09亿 - 短期有息负债66.51亿 = 53.38亿
        "reported_cash_only_cny": 56.80e8,
        "net_cash_note": "2025年末货币资金56.80亿 + 理财63.09亿 = 119.89亿，但同时存在66.51亿短期借款（大额存单质押套利/扩产周转），真实净现金为53.38亿（基本接近纯货币口径56.8亿）。",
        "fy2025_summary": "营收208.75亿(+31.8%)，归母净利44.15亿(+32.7%)，OCF 61.74亿；东鹏特饮156亿(+17.3%，销量份额51.6%超红牛)、补水啦32.7亿(+119%)；分红27.1亿(61%)。",
        "business_thesis": (
            "凭借500ml大金瓶性价比与400万家冰柜终端逆袭红牛的中国能量饮料王者。\n"
            "• 减速现实：特饮在能量饮料赛道销量市占已达51.6%，接近全国化物理天花板，未来必须从30%+高速增速自然收敛至+10%→+3%；第二曲线“补水啦”及其他饮料52.7亿（34.8%毛利率明显低于特饮50.8%），假设增速从+22%逐步收敛至+5%，净利率从16%缓步爬升至18%。\n"
            "• 估值对比：A股858亿市值(PE ~19x)基本合理偏紧；而H股(09980.HK)633亿人民币市值则呈现出明显折价安全边际。"
        ),
        "risk_factors": "特饮大单品全国铺货接近饱和后增速快速换挡风险；补水啦等新品毛利率(34.8%)显著低于主业拉低整体盈利；大股东及高管历史上减持频繁，且“存贷双高”结构需跟踪。",
        "segments": [
            {
                "name": "东鹏特饮(156亿,+10%→+3%)",
                "mode": "revenue_growth",
                "base_revenue": 156.0e8,
                "growth_rates": [0.10, 0.08, 0.07, 0.06, 0.05, 0.04, 0.04, 0.03, 0.03, 0.03],
                "net_margin": 0.23,
                "fcf_conversion": 0.95,
            },
            {
                "name": "补水啦及多品类饮料(52.7亿,+22%→+5%)",
                "mode": "revenue_growth",
                "base_revenue": 52.75e8,
                "growth_rates": [0.22, 0.18, 0.14, 0.11, 0.09, 0.08, 0.07, 0.06, 0.05, 0.05],
                "net_margin": {"start": 0.155, "end": 0.18},
                "fcf_conversion": 0.88,
            },
        ],
    },
    {
        "issuer_id": "600938-sh",
        "primary_ticker": "600938.SH",
        "category": "低成本上游油气巨头 · 强周期与重CapEx约束 (GIANT)",
        "terminal_pe": 8.0,
        "true_net_cash_cny": 1448.95e8,  # 货币资金2146.95亿 - 带息负债698.00亿 = 1448.95亿
        "reported_cash_only_cny": 2146.95e8,
        "net_cash_note": "2025年末货币资金2,146.95亿，减去带息负债698.00亿（含537亿应付债券、51亿长借等）后真实净现金1,448.95亿（远低于单看货币资金的2,147亿）。",
        "fy2025_summary": "营收3,982.2亿(-5.3%)，归母净利1,220.8亿(-11.5%，对应实现油价66.47美元/桶)，OCF 2,090亿，CapEx 1,116亿，FCF 974亿；净产量7.77亿桶油当量(+7%)，桶油成本27.90美元；分红率45%。",
        "business_thesis": (
            "全球成本曲线最左侧的上游油气开采巨头（桶油完全成本仅27.9美元，储量替代率>100%，净证实储量77.7亿桶可采10年+）。\n"
            "• 物理量价+高CapEx现实：假设未来10年产量从7.77亿桶稳步爬坡至9.2亿桶（天然气占比提升），中周期稳态油价按中性65美元/桶折合综合油气实现单价450元/桶当量（叠加少量贸易/其他收入）；**核心约束在于每年高达1,100-1,200亿的勘探开发资本开支（用以维持储量不衰减），导致自由现金流仅占净利润约72%**。\n"
            "• 终局倍数：周期资源股储量有限且受新能源长期替代压制，终局仅给8x PE。即便如此，在1.41万亿市值扣掉1,449亿净现金后，低成本印钞属性仍具强安全边际。"
        ),
        "risk_factors": "若国际油价长期跌破50美元/桶，利润将腰斩；每年超1,100亿刚性资本开支才能维持储量替代；新能源电动车长期对汽柴油需求的替代风险；A股溢价显著高于H股(00883.HK)。",
        "segments": [
            {
                "name": "油气上游产量(7.77→9.20亿桶当量×450元/桶,含65美元中枢)",
                "mode": "unit_economics",
                "market_units": {"start": 7.77e8, "end": 9.20e8},
                "market_share": 1.0,
                "unit_price": 450.0,
                "net_margin": 0.28,
                "fcf_conversion": 0.72,
            },
        ],
    },
    {
        "issuer_id": "000429-sz",
        "primary_ticker": "000429.SZ",
        "category": "有限寿命特许经营 · 揭示净现金与改扩建陷阱 (STONE)",
        "short_category": "有限寿命公路",
        "terminal_pe": 8.0,
        "true_net_cash_cny": -5.70e8,  # 货币资金65.45亿 - 长期借款67.23亿 - 一年内到期1.63亿 - 短借~2.3亿 ≈ -5.7亿
        "reported_cash_only_cny": 65.45e8,
        "net_cash_note": "重大纠偏！AkShare只抓到货币资金65.45亿，但2025年报长期借款高达67.23亿（同比增49%）、一年内到期非流动负债1.63亿及短期借款约2.3亿，真实净现金为负5.7亿元（并非+65亿净现金，差了71亿）！",
        "fy2025_summary": "营收44.70亿(-2.2%)，归母净利18.01亿(+15.3%系广佛高速3.43亿减值转回一次性收益)，扣非净利仅15.23亿(-7.4%)，OCF 35.59亿，70%分红(派现12.6亿)。",
        "business_thesis": (
            "看似低PE+70%高分红的大湾区收息股，但用“真实商业常识”一算就会发现两个致命约束：\n"
            "1) 2025年18亿净利润虚高（扣非仅15.23亿，受深中通道分流广珠/佛开同比承压）；\n"
            "2) 公路特许经营权到期后归零，必须靠广惠改扩建（总投资305.2亿×35%资本金×51%股比≈54.5亿资本开支）续命延寿——前5年建设期资本开支吞噬现金（FCF/NI仅约65%），后5年通车叠加公路高折旧护盾回升至125%，第10年末按剩余收费年期给8x残值PE，且必须扣除真实-5.7亿净负债。"
        ),
        "risk_factors": "2025年利润含3.43亿一次性减值冲回不可持续；广惠等改扩建需约54.5亿资本金投入；部分旧路产收费到期；账面实为净负债而非净现金。",
        "segments": [
            {
                "name": "大湾区收费公路(44.7亿,前稳后靠改扩建延寿,含折旧与CapEx节奏)",
                "mode": "revenue_growth",
                "base_revenue": 44.70e8,
                "growth_rates": [-0.005, -0.005, 0.0, 0.0, 0.01, 0.02, 0.02, 0.01, 0.0, -0.01],
                "net_margin": 0.34,
                "fcf_conversion": [0.65, 0.65, 0.65, 0.70, 0.85, 1.15, 1.25, 1.25, 1.20, 1.15],
            },
        ],
    },
    {
        "issuer_id": "601633-sh",
        "primary_ticker": "601633.SH",
        "category": "反面警示对照 · 重资产周期价格战 (GIANT)",
        "short_category": "反面警示对照",
        "terminal_pe": 6.0,
        "true_net_cash_cny": 198.0e8,  # 货币资金288.46亿 - 短借65.3亿 - 长借(含一年内到期)24.5亿 ≈ 198.6亿
        "reported_cash_only_cny": 288.46e8,
        "net_cash_note": "2025年末货币资金约288.46亿，扣除短期借款65.32亿及长期借款(含一年内到期)24.50亿后真实净现金约198亿。",
        "fy2025_summary": "营收2,228.2亿(+10.2%)，归母净利98.65亿(-22.1%)，**扣非归母净利暴跌至60.59亿(-37.5%，扣非净利率仅2.7%)**；OCF 403.5亿（受应付账款及营运资金波动影响）。",
        "business_thesis": (
            "作为“为什么机械定量初筛必须被业务常识否决”的反面教材对照：\n"
            "• 表面看历史净利润高、账面现金多、H股(02333.HK)5.79港元极便宜；但仔细看2025年报真相：营收增长10%至2,228亿，**扣非归母净利却暴跌37.5%至60.6亿（扣非净利率仅2.7%）**，暴露整车制造在残酷价格战+高研发高CapEx下的艰难生态！\n"
            "• 若按扣非现实净利率2.6%→2.3%（约55亿稳态净利，不再幻想2024年126亿高峰）、重资本开支下50% FCF转化率、终局6x整车竞争PE重算：A股12.18元(1,045亿市值)显著高估（安全边际为负），仅港股极度折价后才有账面残值空间——完美印证巴菲特“远离艰难整车红海”的原则。"
        ),
        "risk_factors": "国内新能源价格战看不到尽头，扣非净利率已跌破3%；海外利润高度依赖俄罗斯等单一地缘高风险市场；重资产持续烧钱迭代。",
        "segments": [
            {
                "name": "整车及零部件制造(2,228亿,+1.5%→+0.5%,价格战下2.6%→2.3%扣非净利率)",
                "mode": "revenue_growth",
                "base_revenue": 2228.2e8,
                "growth_rates": [0.015, 0.015, 0.01, 0.01, 0.01, 0.005, 0.005, 0.005, 0.005, 0.005],
                "net_margin": {"start": 0.026, "end": 0.023},
                "fcf_conversion": 0.50,
            },
        ],
    },
]


def load_company_securities(issuer_id: str) -> list[dict[str, Any]]:
    pub = json.loads((REPO_ROOT / "data/public/companies" / f"{issuer_id}.json").read_text(encoding="utf-8"))
    curated_shares = {
        cv["ticker"]: cv.get("total_shares")
        for cv in (pub.get("curated") or {}).get("valuations", [])
        if cv.get("total_shares")
    }
    fallback_shares = max(
        (float(item["shares_outstanding"]) for item in pub["valuations"] if item.get("shares_outstanding")),
        default=None,
    )
    secs = []
    for v in pub["valuations"]:
        fx_info = v.get("fx") or {}
        total_shares = (
            v["screen"].get("total_shares")
            or (v.get("research") or {}).get("total_shares")
            or curated_shares.get(v["ticker"])
            or fallback_shares
        )
        secs.append({
            "name": pub["name"],
            "ticker": v["ticker"],
            "market": v.get("market"),
            "currency": v["currency"],
            "price": v["price"],
            "total_shares": total_shares,
            "fx_rate": fx_info.get("fx_rate"),
            "gate_status": v["screen"].get("quality_gate_status"),
            "trend_status": (pub.get("trend") or {}).get("status"),
            "screen_intrinsic": v["screen"].get("intrinsic_value_per_share"),
            "screen_mos": v["screen"].get("margin_of_safety"),
        })
    return secs


def run_case_for_security(case: dict[str, Any], sec: dict[str, Any], discount_rate: float) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "formula": "qb-build-v1",
        "ticker": sec["ticker"],
        "base_year": 2025,
        "horizon_years": 10,
        "discount_rate": discount_rate,
        "financial_currency": "CNY",
        "currency": sec["currency"],
        "total_shares": sec["total_shares"],
        "price": sec["price"],
        "net_cash_policy": "REPORTED",
        "net_cash": case["true_net_cash_cny"],
        "segments": case["segments"],
        "terminal": {
            "method": "terminal_multiple",
            "metric": "net_profit",
            "multiple": case["terminal_pe"],
        },
    }
    if sec["currency"] != "CNY":
        payload["fx_rate"] = sec["fx_rate"]
    return math_dcf.value_build_company(payload)


def main() -> None:
    results: list[dict[str, Any]] = []
    for case in CURATED_CASES:
        secs = load_company_securities(case["issuer_id"])
        sec_outputs = []
        for sec in secs:
            r_cgb = run_case_for_security(case, sec, CGB_10Y_YIELD)
            r_5 = run_case_for_security(case, sec, STRESS_5_RATE)
            r_8 = run_case_for_security(case, sec, STRESS_8_RATE)
            sec_outputs.append({
                "security": sec,
                "cgb_1_5pct": r_cgb,
                "stress_5pct": r_5,
                "stress_8pct": r_8,
            })
        results.append({
            "case": case,
            "securities": sec_outputs,
        })

    # Write JSON artifact
    out_json = REPO_ROOT / "analysis/buffett_maogugu_results.json"
    out_json.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    # Render rich Markdown report
    lines: list[str] = [
        "# 巴菲特 · 芒格 · 段永平「毛估估」10年现金流折现研究（qb-build-v1）",
        "",
        "> **核心基准**：以 **中国10年期国债收益率 `1.5033%`（2026-12-18 CFETS）** 作为无风险机会成本折现率；拒绝机械外推历史高增速，全部从**生意本质、物理量价天花板、资本开支吞噬与资产负债表真实净现金家底（货币资金+银行理财/定期存单 − 全部有息负债及财务公司内部存款）**出发，用 `qb-build-v1` 确定性引擎推演未来10年自由现金流，并以与商业耐久度匹配的**终局合理市盈率（6x–16x PE）**折现汇总。",
        "> 同时附带 **`5.0%` 与 `8.0%` 机会成本压力测试**，避免超低利率幻觉下买贵。",
        "",
        "---",
        "",
        "## 一、全榜单总览（按国债 1.5033% 折现安全边际排序）",
        "",
        "| 证券代码 | 公司 | 分类 | 现价 | 真实净现金(亿) | 终局PE | Y1→Y10净利(亿) | 国债1.50%内在价值 | 安全边际(国债) | 5%折现价值 | 8%折现价值 |",
        "|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]

    flat_rows = []
    for entry in results:
        c = entry["case"]
        for so in entry["securities"]:
            sec = so["security"]
            r1 = so["cgb_1_5pct"]
            r5 = so["stress_5pct"]
            r8 = so["stress_8pct"]
            mos = r1["margin_of_safety"]
            flat_rows.append((mos if mos is not None else -999.0, c, sec, r1, r5, r8))

    flat_rows.sort(key=lambda x: x[0], reverse=True)
    for _, c, sec, r1, r5, r8 in flat_rows:
        ccy = sec["currency"]
        y1_ni = r1["yearly_schedule"][0]["net_profit"] / 1e8
        y10_ni = r1["yearly_schedule"][-1]["net_profit"] / 1e8
        mos_str = f"{r1['margin_of_safety']*100:+.1f}%" if r1["margin_of_safety"] is not None else "N/A"
        cat_short = c.get("short_category") or c["category"].split("·")[0].split("(")[0].strip()
        lines.append(
            f"| {sec['ticker']} | {sec['name']} | {cat_short} | "
            f"{sec['price']:.2f} {ccy} | {c['true_net_cash_cny']/1e8:,.1f} | {c['terminal_pe']:.0f}x | "
            f"{y1_ni:,.1f}→{y10_ni:,.1f} | {r1['intrinsic_value_per_share']:.2f} {ccy} | **{mos_str}** | "
            f"{r5['intrinsic_value_per_share']:.2f} | {r8['intrinsic_value_per_share']:.2f} |"
        )

    lines.extend([
        "",
        "---",
        "",
        "## 二、逐家商业本质、资产负债表排雷与10年「毛估估」明细",
        "",
    ])

    for idx, entry in enumerate(results, 1):
        c = entry["case"]
        so0 = entry["securities"][0]
        sec0 = so0["security"]
        r1_0 = so0["cgb_1_5pct"]
        sched = r1_0["yearly_schedule"]
        y1, y5, y10 = sched[0], sched[4], sched[-1]

        lines.extend([
            f"### {idx}. {sec0['name']}（{', '.join(s['security']['ticker'] for s in entry['securities'])}）—— {c['category']}",
            "",
            f"- **2025年报实绩**：{c['fy2025_summary']}",
            f"- **真实净现金核查**：**{c['true_net_cash_cny']/1e8:,.2f} 亿元**（对照软件仅看货币资金：{c['reported_cash_only_cny']/1e8:,.2f} 亿元）—— {c['net_cash_note']}",
            "- **商业模式与物理量价拆解**：",
        ])
        for line in c["business_thesis"].split("\n"):
            lines.append(f"  {line}")

        lines.extend([
            "",
            f"- **10年推演汇总（按人民币口径，终局 {c['terminal_pe']:.0f}x PE，国债 `1.5033%` 折现）**：",
            f"  - 第1年（2026E）：营收 `{y1['revenue']/1e8:,.2f}亿`，净利 `{y1['net_profit']/1e8:,.2f}亿`，FCF `{y1['fcf']/1e8:,.2f}亿`",
            f"  - 第5年（2030E）：营收 `{y5['revenue']/1e8:,.2f}亿`，净利 `{y5['net_profit']/1e8:,.2f}亿`，FCF `{y5['fcf']/1e8:,.2f}亿`",
            f"  - 第10年（2035E）：营收 `{y10['revenue']/1e8:,.2f}亿`，净利 `{y10['net_profit']/1e8:,.2f}亿`，FCF `{y10['fcf']/1e8:,.2f}亿`",
            f"  - 10年自由现金流现值总和：`{r1_0['pv_cash_flows_financial_currency']/1e8:,.2f}亿`",
            f"  - 第10年末终局价值（`{y10['net_profit']/1e8:,.2f}亿 × {c['terminal_pe']:.0f}x` = `{r1_0['terminal_value_financial_currency']/1e8:,.2f}亿`）折现至今日现值：`{r1_0['pv_terminal_value_financial_currency']/1e8:,.2f}亿`",
            f"  - **企业内在总价值** = `{r1_0['pv_cash_flows_financial_currency']/1e8:,.2f}亿` + `{r1_0['pv_terminal_value_financial_currency']/1e8:,.2f}亿` + 净现金 `{c['true_net_cash_cny']/1e8:,.2f}亿` = **`{r1_0['equity_value_financial_currency']/1e8:,.2f} 亿元`**",
            "",
        ])

        lines.append("| 挂牌证券 | 现价 | 现市值(亿) | 国债1.50%每股价值 | 安全边际(国债) | 5%折现每股 | 8%折现每股 |")
        lines.append("|---|---:|---:|---:|---:|---:|---:|")
        for so in entry["securities"]:
            s = so["security"]
            r1 = so["cgb_1_5pct"]
            r5 = so["stress_5pct"]
            r8 = so["stress_8pct"]
            mcap = s["price"] * s["total_shares"] / 1e8
            mos = f"{r1['margin_of_safety']*100:+.2f}%" if r1["margin_of_safety"] is not None else "N/A"
            lines.append(
                f"| {s['ticker']} | {s['price']:.2f} {s['currency']} | {mcap:,.1f} {s['currency']} | "
                f"**{r1['intrinsic_value_per_share']:.2f} {s['currency']}** | **{mos}** | "
                f"{r5['intrinsic_value_per_share']:.2f} | {r8['intrinsic_value_per_share']:.2f} |"
            )

        # Extra comparison note for 605305.SH pure-cash vs inclusive-cash
        if c["issuer_id"] == "605305-sh":
            pure_res = math_dcf.value_build_company({
                "formula": "qb-build-v1", "ticker": "605305.SH", "base_year": 2025, "horizon_years": 10,
                "discount_rate": CGB_10Y_YIELD, "financial_currency": "CNY", "currency": "CNY",
                "total_shares": sec0["total_shares"], "price": sec0["price"],
                "net_cash_policy": "REPORTED", "net_cash": c["reported_cash_only_cny"],
                "segments": c["segments"], "terminal": {"method": "terminal_multiple", "metric": "net_profit", "multiple": 10.0},
            })
            lines.append(
                f"\n  > **口径对照（中际联合）**：若不计银行理财，仅按财报“货币资金 `10.36亿`”保守折算，总估值 `{pure_res['equity_value_financial_currency']/1e8:,.2f}亿`（`{pure_res['intrinsic_value_per_share']:.2f}元/股`，安全边际 `{pure_res['margin_of_safety']*100:+.2f}%`）；计入保守理财后为 `{r1_0['equity_value_financial_currency']/1e8:,.2f}亿`（`{r1_0['intrinsic_value_per_share']:.2f}元/股`，安全边际 `{r1_0['margin_of_safety']*100:+.2f}%`）。"
            )

        lines.extend([
            f"- **核心风险与反证**：{c['risk_factors']}",
            "",
        ])

    out_md = REPO_ROOT / "analysis/buffett_maogugu_summary.md"
    out_md.write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {out_json} and {out_md} ({len(results)} issuers, {len(flat_rows)} securities)")


if __name__ == "__main__":
    main()
