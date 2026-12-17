# QuantBee · 外部研究 Agent 操作手册

## 0. 首条命令：读取全市场索引和示例档案

在仓库根目录执行（Python 3.11+，只读，不联网）。打印覆盖情况和 `600519.SH` 的财务快照，刻意不展示股价、估值、排名和旧结论。

```bash
python3 -c 'import json; i=json.load(open("data/index.json")); c=json.load(open("data/companies/600519.SH.json")); print(i["as_of"], i["counts"]); print(c["ticker"], c["name"], c["sector"], c["financial_currency"], c["financials"])'
```

只处理本次指定的公司。未指定时，按以下规则从 `i["companies"]` 领一家公司；只向盲测环节传代码和身份，不传筛选结果。优先复核 `OUTDATED`，其次 `UNRESEARCHED` 中 `screen_bucket == "DEEP_VALUE"`（安全边际 ≥ 30%）或 `marginal_trend == "IMPROVING"` 的公司，最后其余未研究公司；同级按 `ticker` 升序。无候选则结束。索引是已同步公司池，不保证覆盖全部上市公司。

一次任务只改 `data/companies/{ticker}.json` 和自动生成的 `data/index.json`。保留前导零和交易所后缀。先查 `git status --short`，在干净的独立工作分支上作业；发现目标冲突、代码与文件名不符、文件缺失时停止并报告。不要批量同步、改引擎、改 Schema 或覆盖他人工作。缺依赖时在虚拟环境执行 `python3 -m pip install -e '.[dev]'`。

## 1. 信息来源铁律

- **只允许原件**：法定披露（定期报告及附注、招股书、公告等）、交易所问询函及正式回复、发行人官网正式投资者关系材料。优先核对交易所、巨潮资讯、披露易及公司 IR 原文。公司自述标明「公司称」，不当作独立证实。
- **禁止引用或借用观点**：财经新闻、媒体转载、自媒体、股吧、雪球、论坛、券商研报、卖方目标价、搜索摘要和模型记忆。行情及 `data_quality.sources` 只用于快照与核对，不是研究证据。域名黑名单只是一道下限，不是白名单。
- 逐条打开原文，确认主体、发布方、报告期、单位、合并口径及更正版本。每个关键判断用 `[1]` 等序号指向 `citations` 的对应项。`title` 用原题、`url` 用可直达原文的 HTTP(S) 链接、`doc_type` 用 Schema 枚举（如 `annual_report`、`exchange_reply`、`official_ir`），补齐 `publisher`、`period`、`note`（页码、附注号、表名或段落及支持的事实）。不编造链接、数字或页码。
- 原文不可获取、材料互相矛盾且无法消解，或证据不足以完成研究时，停止本轮、报告缺口，**不要**把空白档案标为 `RESEARCHED`。不要把未披露当作零。

## 2. 先盲测，后揭价

不打开前端、原始索引排序、目标档案的行情/估值/旧研究字段。先从一手披露独立形成书面底稿，冻结下列判断及假设；不要为迎合现价或折价线反向调整参数。

| 档案字段 | 必答问题 |
| --- | --- |
| `business_moat` | 谁为哪项产品付钱？为什么不换供应商？量价、资本强度、维持性资本开支有哪些可核对的依据？ |
| `forensic_check` | 利润能否转为现金？核对应收、存货、应付、资本化、关联占款、受限资金、债务、分红和回购。分别列事实、异常与解释。 |
| `kill_switch` | 只写一个最强反证：哪项可观察事实、什么期间或阈值一旦出现，就推翻上述逻辑？写明下一次查哪份披露。 |
| `one_sentence_thesis` | 一句话概括价值来源与关键约束，允许得出“不低估”或“不适用”，不写目标价。 |

同时记录正常化方法、折现率、增长率、净现金调整及依据。核对近两个相邻财年，区分财报币种与交易币种。底稿及临时文件放仓库外；此后才可读取 `market_cap` 等行情字段并与旧研究核对。

## 3. 强制调用 CLI 复算

**禁止大模型口算估值、手写折价率或手判趋势。** 下例从示例档案提取输入，调用原有函数得到 OCF − 全部 CapEx 口径的所有者收益。换成目标 `TICKER`，在同一 shell 运行；示例参数只是复算演示，不是研究结论。

```bash
export TICKER=600519.SH
export WORK="$(mktemp -d)"
python3 - <<'PY'
import json, os
from pathlib import Path
from engine.math_dcf import owner_earnings_from_ocf

code = os.environ['TICKER']
c = json.loads(Path(f'data/companies/{code}.json').read_text(encoding='utf-8'))
assert c['ticker'] == code
years = sorted(c['financials'], key=lambda f: f['year'])
cur = years[-1] if years else {}
prev = years[-2] if len(years) > 1 and years[-2]['year'] == cur['year'] - 1 else {}
def period(row):
    return dict(row, period=f"FY{row['year']}") if row else None
ocf, capex = cur.get('ocf'), cur.get('capex')
a = {k: c[k] for k in ('ticker', 'currency', 'financial_currency', 'market_cap', 'is_financial_or_reit')}
a.update(period=(period(cur) or {}).get('period'), discount_rate=0.09, base_growth_rate=0.03,
         owner_earnings=owner_earnings_from_ocf(ocf, capex) if None not in (ocf, capex) else None,
         net_cash=cur.get('net_cash'), extra_inputs={'ocf': ocf, 'capex': capex},
         trend={'current': period(cur), 'previous': period(prev)})
for key in ('fx_rate', 'fx_date', 'fx_source'):
    a[key] = c['valuation_inputs'].get(key)
Path(os.environ['WORK'], 'assumptions.json').write_text(json.dumps(a, ensure_ascii=False, indent=2), encoding='utf-8')
PY
```

逐项以盲测底稿和原文核准 `$WORK/assumptions.json`，再执行：

```bash
python3 -m engine.math_dcf --input "$WORK/assumptions.json" --output "$WORK/result.json"
```

- 金额为**完整货币单位**，不是万元、亿元或每股值；比率用小数。`discount_rate` 须为正，`0 ≤ base_growth_rate ≤ discount_rate − 0.005`。`net_cash` 在财报币种下扣除有息负债、少数权益等，说明可分配性及调整。引擎缺省按 0 调整，不能把缺失伪装成已核实的 0。
- 两种口径二选一。传 `owner_earnings` 时它优先，单传 `ocf`、`capex` 不会自动相减。改用 EBIT 口径就**删除** `owner_earnings`，传入 `ebit`、`tax_rate`、`da`、`maintenance_capex`，将正常化依据放入 `extra_inputs`，不要覆盖公式标识。更新财年输入时同时核对 `financials` 和 `trend.current/previous`。
- `market_cap` 为交易币种总市值。异币种时 1 单位财报币种 = `fx_rate` 单位交易币种，保留 `fx_source`、`fx_date`。无汇率不能混算。银行、保险、券商、地产开发、REIT 等保留 `is_financial_or_reit: true`，接受 `VALUATION_NOT_APPLICABLE` 和空值。数据不足接受 `INSUFFICIENT_DATA` 和原因，不补假数、不强制入选。

## 4. 写档、校验、提交

1. 以 `schemas/company.schema.json` 为唯一规范。核对输出 `ticker`、`formula` 及期间。用 `result["valuation"]` **整体更新公司顶层的同名字段**（含 `valuation_inputs`、状态和原因）；不要添加 `valuation` 外壳。将 `result["trend"]["marginal_trend"]` 写到顶层 `marginal_trend`，其余趋势字段原样写到 `trend_signals`。不得手改 CLI 数字。输入变动必须重跑。
2. 填入第 2 节四个字符串和第 1 节的 `citations` 数组。证据、底稿和复算完整后才写 `research_status: "RESEARCHED"`，`filing_period` 用所依据期间（如 `FY2025`），`updated_at` 用实际 UTC ISO 8601 时间。保留已有数据来源、行情日期和未消除的 `data_quality.warnings/gaps`，记录口径差异。UTF-8、两空格缩进、末尾换行，不加自定义顶层字段。
3. 以下命令必须全部成功。`--check` 只校验档案，不写也不比对索引；必须另跑生成命令。失败时修复对应公司再全量重跑，绝不手改 `data/index.json` 或绕过校验。

```bash
python3 -m engine.build_index --check &&
python3 -m engine.build_index &&
python3 -m pytest -q &&
git diff --check &&
git diff -- "data/companies/$TICKER.json" data/index.json
```

4. 复核 diff、证据可访问性、币种与空值，确认没有他人修改、无关公司、缓存或临时文件后，仅提交这两条路径并推送当前工作分支。推送失败时保留本地提交并报告，禁止强推。

```bash
git add -- "data/companies/$TICKER.json" data/index.json &&
git commit -m "research: $TICKER 一手披露复核与 CLI 复算" -- "data/companies/$TICKER.json" data/index.json &&
git push -u origin HEAD
```

交接时报告代码、财报期、研究状态、估值适用性、唯一反证、未解决缺口、校验结果和提交号。估值仅为假设下的研究快照，不构成投资建议。
