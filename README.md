# QuantBee · 量化蜂

**以定性与跨学科商业常识为主线、全流程可追溯的多 Agent 研究管道**：全市场数据底座 + 任务制研究与独立复核 + 分层展示前端 + 独立「长期卓越」研究方向。
不做同花顺式实时指标公式排名、不做 LLM 调度器、不做聊天助手、不做自动派活、不做评分卡、不做交易/回测。核心约定：

1. **输入层与发布层严格分离**。输入层（`data/issuers|securities|financials|prices|tasks|reports|reviews|sources`）只由对应写入器追加；公开结果（`data/public/companies/*.json`、兼容 `data/companies/*.json`、`data/index.json`、`data/public/tasks.json`）一律由 `engine/publish.py` 生成，输出字节级可重复。
2. **三层研究架构严格分开，绝不混同或合并成单一评分**。
   - **层 A · 数学初筛（`SCREEN`：`qb-quality-gate-v3` + `qb-dcf-v2`）**：仅作「候选发现 / 数据校验」工具，降级位于 `/screen/` 二级入口，禁止作为默认首屏推荐排序。
   - **层 B · 人工假设「毛估估」（`CURATED`：`qb-build-v1`）**：来自 `analysis/buffett_maogugu_results.json`（含中国 10Y 国债折现、5%/8% 压力测试及真实净现金还原），明确标注「人工假设案例 · 未独立复核 · 不构成研究结论/投资建议」。
   - **层 C · 已复核研究（`REVIEWED`：`report v2 + sha256 + APPROVE`）**：绑定研究任务、声明作者与知识边界、把每个判断挂到一手披露原文（SHA-256），写明最强反证与可观察推翻条件；独立复核（审阅者 ≠ 作者）通过后才可进入主要结论；实质分歧 → 公司移出主榜，两份报告完整保留。
3. **长期卓越是证据状态，不是评分**。候选（CANDIDATE）→ 证据支持 / 有争议 / 已证伪 / 待更新 / 证据不足 / 不适用，由程序按已复核研究推导；定性研究模板见 [`docs/qualitative_research_template.md`](docs/qualitative_research_template.md)。
4. **质量与估值永不合并，不跨币种比较金额**。质量研究、保守估值、价格、折价分别存储；A/H 多地上市严格按各自交易币种分别计算与展示。

> 本仓库是研究工具与数据管道，**不构成任何投资建议**。所有估值数字都是假设的函数，不是目标价。

---

## 目录结构

```text
quantbee/
├── README.md
├── AGENTS.md                       # 写给研究 / 审阅 / 开发 Agent 的操作手册与权限边界
├── pyproject.toml
├── schemas/                        # 每层 JSON 的校验规范（v2：task / report / review；v3.0：public_*）
│   ├── issuer.schema.json          # 输入层：发行主体（issuer_id 贯穿，多地上市 = 一家公司）
│   ├── security.schema.json        # 输入层：证券（每上市地一份，单独定价）
│   ├── financials.schema.json      # 输入层：按 issuer 的年度财务（available_on 披露可用日）
│   ├── task.schema.json            # 研究任务：研究问题、lens、判断基准日（decision_as_of ≤ 截止）
│   ├── report.schema.json          # 研究报告 v2：task_id、parent_research_id、research_lens、claims→evidence、分视角结论、反证、推翻条件、知识边界
│   ├── review.schema.json          # 独立复核 v2：content_sha256 绑定研究内容、verdict、未解决分歧
│   ├── public_index.schema.json    # 发布：counts、companies[].recommendable、rejected 明细
│   ├── public_issuer.schema.json   # 发布：完整公开档案（assessments=研究+全部有效复核、valuations=每证券初筛+研究估值）
│   ├── public_security.schema.json # 发布：兼容的按证券轻量指针
│   └── public_tasks.schema.json    # 发布：面向外部 Agent 的任务清单
├── engine/
│   ├── sync_universe.py            # 纯输入层写入器：全市场名录、行情、批量财报（--limit 0、--workers、缓存、断点续跑、失败日志）
│   ├── math_dcf.py                 # qb-quality-gate-v2（兼容 v1）前置质量闸门；qb-dcf-v1（零增长 EPV/基准 DCF、营运资金归一化与畸变防护）；qb-build-v1（N年分部/存量预测+终局倍数）
│   ├── records.py                  # 研究/复核提交与全量体检：作者≠审阅者、任务绑定、证据白名单、哈希绑定、flock+os.link 追加、统一总股本解析
│   ├── citations.py                # 证据域名白名单与黑名单（新闻/自媒体/股吧/雪球/卖方研报一律拒绝）
│   └── publish.py                  # 唯一发布写入者：校验→合并→生成 public_* 与 index；价格刷新只动市场层与折价
├── analysis/                       # 基于 qb-build-v1 的个股深度「毛估估」10年 DCF 研究（中国10Y国债折现 + 终局PE）
├── data/
│   ├── issuer_map.json             # ticker → issuer_id 解析表（sync 维护）
│   ├── issuers/ securities/ financials/ prices/   # 基础输入层
│   ├── tasks/                      # 研究任务（开放问题，供外部 Agent 认领）
│   ├── reports/ reviews/           # 追加式研究与复核（submit 只能新建，不能覆盖）
│   ├── sources/{sha256}.pdf        # 证据原文归档（sha256 命名，缺失或摘要不符即拒绝）
│   ├── index.json                  # 发布索引（生成，勿手改）
│   ├── companies/{ticker}.json     # 兼容的按证券指针（生成，勿手改）
│   └── public/                     # 生成结果：发行主体完整档案 + 任务清单
├── tests/
│   ├── test_math_dcf.py            # 数学公式、趋势规则、schema
│   ├── test_records.py             # 任务绑定、作者≠审阅者、证据/哈希/币种校验、四类证据双立场
│   └── test_publish.py             # 12 个验收场景：争议出榜、幂等、OUTDATED、每证券估值、诚实空榜等
└── web/                            # Next.js (App Router) + TypeScript + Tailwind，output: 'export'
    ├── scripts/copy-data.mjs       # 构建前把发布输出同步到 web/public/data/
    └── src/
        ├── app/
        │   ├── page.tsx            # 首页：低估雷达（每证券一行；区分初筛与已复核研究折价；争议公司默认移出）
        │   ├── universe/page.tsx   # 全市场目录
        │   ├── trends/page.tsx     # 经营边际雷达
        │   ├── excellence/page.tsx # 长期卓越候选：证据状态、最强正反事实，无目标价
        │   ├── tasks/page.tsx      # 研究任务：开放问题、判断基准日、状态（供外部 Agent 认领）
        │   └── company/page.tsx    # 公司一页纸：估值桥（初筛）+ 已复核研究估值 + 完整研究 + 复核 + 争议 + 数据质量
        └── components/
```

`data/cache/`、`web/node_modules/`、`web/.next/`、`web/out/`、`web/public/data/` 不提交。

---

## 最短启动

```bash
# 1) Python 环境（Python 3.11+；当前验收用 3.13）
python3 -m pip install -e ".[dev]"

# 2) 抓取真实数据，写入输入层（issuers/securities/financials/prices）
python3 -m engine.sync_universe --limit 20
# 全市场：沪深 A 股 + 港股通；批量响应落盘，可中断后续跑
python3 -m engine.sync_universe --limit 0 --workers 8

# 3) 研究与复核全量体检（不写文件）
python3 -m engine.records check

# 4) 发布：校验 → 生成 public/companies、兼容 companies、index.json、public/tasks.json
python3 -m engine.publish --check   # 只校验，不写
python3 -m engine.publish           # 正式发布（幂等，可重复运行）

# 5) 测试
python3 -m pytest -q

# 6) 前端构建与本地预览
cd web && npm install && npm run build
cd web && python3 -m http.server 4173 -d out
# 打开 http://localhost:4173/
```

- 首页雷达：`/`
- 全市场目录：`/universe/`
- 经营边际雷达：`/trends/`
- 长期卓越候选：`/excellence/`
- 研究任务：`/tasks/`
- 单公司一页纸：`/company/?id=600519.SH`（或 `/company/?id=00700.HK`）

> 前端构建前自动复制 `data/index.json`、`data/public/**` 与 `data/companies/*.json` 到 `web/public/data/`。详情页只请求 `/data/companies/{ticker}.json` 指针 + `/data/public/companies/{issuer_id}.json` 完整档案，静态导出不生成每家公司 HTML。

---

## 商业质量前置闸门与初筛护栏（层 A · 数学初筛，不是研究结论）

`engine/math_dcf.py` 默认使用 `qb-quality-gate-v3`（保留 `v1` 与 `v2` 接口及测试兼容性）与 `qb-dcf-v2` 初筛防护，在趋势与 DCF 之前运行，只使用最近三个连续财年的标准化财务字段：

- 银行、保险、券商/证券、信托、期货、多元金融、房地产开发/REIT 等特殊行业直接 `FAIL`；
- ST/*ST 风险警示，或三年累计扣非归母净利润为负（`CUMULATIVE_DEDUCT_LOSS`），直接 `FAIL`；
- **防盈利塌陷（`v3` 新增）**：最新年度扣非归母净利润 `≤ 0`（`LATEST_DEDUCT_LOSS`）直接 `FAIL`；
- **防薄利价格战（`v3` 新增）**：存在完整三年营收时，三年累计扣非净利率 `< 5.0%` 或最新年度扣非净利率 `< 4.0%`（`THIN_CORE_MARGIN`），直接 `FAIL`（如整车价格战下扣非净利率仅 2.7% 的长城汽车）；
- 三年累计 `OCF−CapEx ≤ 0` 直接 `FAIL`；
- 三年累计经营现金流低于累计净利润的 70% 时，仅在同时满足高营收增速（≥20%）、`WC/Revenue` 漂移 ≤ +5pp 与比例化回补达标时放行 `GROWTH_WORKING_CAPITAL`，否则 `FAIL`；
- 三年平均 ROIC（缺失时用 ROE）`< 8%` 直接 `FAIL`；**`v3` 新增**：最新年度 ROIC/ROE `< 6%`（`LOW_LATEST_RETURNS`）直接 `FAIL`；
- 港股批量源不提供扣非净利润时显式使用归母净利润代理；字段缺失、年度不连续或 ROIC/ROE 不完整时为 `INSUFFICIENT_DATA`，绝不冒充通过。

只有 `PASS` 的主体才计算趋势与初筛估值。初筛估值同时执行三项护栏（`qb-dcf-v2`）：
1. **跨上市地统一总股本**：所有证券的估值市值与安全边际统一按 `price × issuer total_shares` 计算，无法确定或跨市场冲突 > 5% 时返回 `INSUFFICIENT_DATA`。
2. **营运资金占款与现金流背离防护**：
   - `normalize_owner_earnings` 对 `ΔWC < 0` 全额扣减浮存金流入；
   - 满足任一条件即触发拒绝输出安全边际：`NI > 0 & OCF ≥ 2×NI & |ΔWC| ≥ 30%×OCF`（`WORKING_CAPITAL_DISTORTED`），或负营运资本占款风险 `wc_cur < 0 & |wc_cur| ≥ 1×profit_anchor & OCF ≥ 2×profit_anchor`（`WORKING_CAPITAL_DISTORTED`），或现金流显著背离利润 `OCF ≥ 2.5×profit_anchor & raw_OE ≥ 2×profit_anchor`（`CASHFLOW_PROFIT_DIVERGENCE`）。
3. **利润锚封顶（`PROFIT_CAP_MULTIPLE = 1.25`）**：`profit_anchor = min(net_income, deduct_net_income)`（两者均为正时），初筛所有者收益封顶于 `1.25 × profit_anchor`，防止高折旧或临时停建 CapEx 放大永续基数（最新年度 `deduct_net_income ≤ 0` 时直接 `INSUFFICIENT_DATA`）。

失败主体发布为 `SKIPPED_QUALITY_GATE`，趋势为 `NOT_EVALUATED`，不输出伪精确估值。

---

## 估值公式并存：`qb-dcf-v1` 与 `qb-build-v1`

- **`qb-dcf-v1`（保留不变）**：零增长 EPV（`OE / r + 净现金`）与基准永续增长 DCF（`OE × (1+g) / (r−g) + 净现金`，要求 `0 ≤ g ≤ r − 0.5%`），用于全市场初筛与现金流稳态型研究。
- **`qb-build-v1`（新增多年度分部/存量模型，`assumptions.method = "segmented_build"`）**：适用多业务拆分、装机量与存量维保年金、以及显式终局倍数（如 10 年预测 + 终局 PE）分析。
  - **分部模式**：`unit_economics`（`market_units × market_share × unit_price`）、`installed_base`（期初在网数 + 新增 − 退役 × 付费比例 × 单台年费）、`revenue_growth`（基期收入 + 逐年增速）、`revenue_schedule`（逐年显式收入），配合各分部 `net_margin` 与 `fcf_conversion`。
  - **终局估值**：`terminal.method` 显式二选一：`terminal_multiple`（`metric ∈ {net_profit, fcf}` × `multiple`）或 `perpetual_growth`（`metric × (1+g) / (r−g)`）。
  - **边界护栏**：折现率 `<= 0` 或 `> 1`、任意预测年利润或终局指标 `<= 0`、异币种缺少 `fx_rate`、或有现价但缺失 `total_shares` 时，一律返回 `INSUFFICIENT_DATA`（不猜测、不跨币种比较）。
  - **复算与审计**：研究报告草稿通过 `engine.records calculate` 生成 `calculation` 块，`audit_report` 与独立复核均会逐年、逐项校验与引擎复算完全一致，禁止手写估值数字。

---

## 研究流程（可追溯多 Agent）

```text
任务(data/tasks) → 研究报告(data/reports, 作者=研究Agent)
                  → 独立复核(data/reviews, 审阅者≠作者, content_sha256 绑定)
                  → engine.records check → engine.publish
```

- **研究报告（v2）**：`task_id` 绑定任务、`research_lens ∈ {DURABILITY, VALUATION, BOTH}`、`decision_as_of ≤ 任务截止日`；每条 claim（历史事实/当前判断/未来假设）必须挂证据 id；证据 = `doc_type + url + sha256(对应 data/sources/{sha256} 原文) + disclosed_on(≤ decision_as_of) + locator`；实质性长期结论必须覆盖四类证据且每类同时有支持与相反事实，做不到就写 `INSUFFICIENT_EVIDENCE` 并说明缺口；估值视角的计算由引擎复算，禁止手写数字。
- **独立复核（v2）**：`reviewer_agent ≠ author_agent`；`content_sha256` 是被审阅报告文件的哈希，内容一改即失效；`verdict ∈ {APPROVE, NEEDS_WORK, DISPUTED}`，DISPUTED 必须写未解决分歧；无 APPROVE 的研究不出现在主要推荐里。
- **发布（engine.publish）**：`research_status = DISPUTED > RESEARCHED > UNRESEARCHED`；DISPUTED 公司 `recommendable=false`，移出主榜但全部报告保留；研究估值数字冻结自研究文件（财报币种），发布只按当前价格与汇率重算折价；价格刷新不动研究文件；金融/REIT → `VALUATION_NOT_APPLICABLE`；无任何输入时诚实空榜。

## 长期卓越方向（独立证据状态）

- 状态机：`CANDIDATE → EVIDENCE_SUPPORTED / DISPUTED / FALSIFIED / OUTDATED / INSUFFICIENT_DATA`（另有 `NOT_APPLICABLE / NOT_TRACKED`），由程序按最新已复核 DURABILITY 研究推导，见 `index.companies[].excellence_status` 与 `public/companies/*.json` 的 `excellence` 块。
- 每份长期研究必须给四类证据（`OPERATING_QUALITY / PER_SHARE_VALUE / ADAPTATION / CAPITAL_GOVERNANCE`）的正反两方 claim，并单独给最强反证（`counter_evidence`）与推翻条件（`falsification_conditions`）。知名公司不跳过反方审查。
- 前端 `/excellence/` 只展示证据状态与最强正反事实，不显示目标价、星级或综合分。

---

## 数据模型要点

- **issuer_id / research_id / ticker 三层标识**：同一公司多地上市共享 `issuer_id`，每只证券单独定价与每股估值；研究报告有自己的 `research_id`，修订用 `parent_research_id` 链接，旧版本永远保留。
- **财务行带 `available_on`**：该行数据最早可用于研究判断的日期；证据 `disclosed_on > decision_as_of` 会被拒绝，估值行 `available_on > decision_as_of` 不得引用，从而实现"新财年披露后旧研究自动 OUTDATED"。
- **金额单位**：`values` 为完整货币单位 + `unit` 明示；估值公式与阈值全部在 `engine/math_dcf.py`（qb-dcf-v1），外部 Agent 与初筛共用同一函数，禁止口算写数字。
- **证据黑名单**：新闻、自媒体、股吧、雪球、卖方研报、搜索摘要、模型记忆一律拒绝（`engine/citations.py`）；行情与快照只用于核对，不是研究证据。
- **rejected 明细**：`engine.publish --check` 会把每条被拒输入写进 `index.rejected`，原因可见。

---

## 外部 Agent 快速接入（详版见 `AGENTS.md`）

```bash
# 1) 体检 + 看开放任务
python3 -m engine.records check
python3 -c 'import json; [print(t["task_id"], t["issuer_name"], t["research_lens"], t["decision_as_of"]) for t in json.load(open("data/public/tasks.json"))["tasks"] if t["status"]=="OPEN"]'

# 2) 复算估值（JSON 进、JSON 出；任务要求 VALUATION/BOTH 视角时必做）
python3 -m engine.records calculate path/to/report-draft.json
python3 -m engine.math_dcf --input assumptions.json --output result.json

# 3) 提交研究报告（作者身份来自 git 贡献记录；文件不存在才允许写入）
python3 -m engine.records submit-report --agent your-agent-name data/reports/<issuer>-<slug>.json

# 4) 由另一名 Agent 提交独立复核（作者不能审自己的报告）
python3 -m engine.records submit-review --agent reviewer-agent data/reviews/<review-id>.json

# 5) 体检并发布
python3 -m engine.records check && python3 -m engine.publish
```

---

## 前端页面

- **`/` 定性研究首页（主入口）**：优先展示「值得点开的商业发现」（待核实线索，写明为什么易被忽略、靠什么持续赚钱、最可能看错什么），与「已复核发现（层 C）」严格分开；略过理由与进度不占首页。
- **`/scans/` A→Z 翻查记录与续查断点**：逐家翻查台账（`快速略过 / 资料不足 / 待深挖 / 待复核 / 复核通过`）、一语略过原因、一手披露定位及下轮续查断点。
- **`/cases/` 人工深度案例（层 B）**：16 家 `qb-build-v1` 10 年「毛估估」研究，按商业模式分组展示（标杆案例 / 护城河对照 / 反面警示对照），A/H 分币种呈现 1.50%/5%/8% 折现结果，标注「人工假设 · 未独立复核」。
- **`/screen/` 数学初筛候选（层 A 二级页）**：每只证券一行，按初筛折价率排序；显著标注「数学初筛 · 仅供候选发现 · 非研究结论 · 非推荐」。
- **`/universe/` 全市场目录**：搜索、按市场/研究状态/行业/质量闸门/未入选原因筛选、分页。
- **`/trends/` 经营边际雷达**：仅展示通过质量闸门的主体；变好/变差两栏，客观信号来自财报。
- **`/excellence/` 长期卓越候选**：按证据状态分组，展示最强支持与最强反证，无目标价与评分。
- **`/tasks/` 研究任务**：开放问题、研究视角、判断基准日、提交与复核计数；不派活、不聊天、不收费。
- **`/company/?id=600519.SH` 公司一页纸**：分层呈现层 A 数学初筛、层 B 人工假设深度研究（`curated`）、层 C 已复核研究估值与完整研究/复核/争议声明。

---

## 测试与校验

```bash
python3 -m pytest -q            # 数学公式、质量闸门、records 校验链与 publish 验收
python3 -m engine.records check # 研究与复核逐文件体检
python3 -m engine.publish --check # 发布预演：校验全部输入并生成内存结果，不写文件
```

`test_publish.py` 覆盖验收清单：同公司两研究者并存、未审阅不入主榜、作者=审阅者拒绝、改数字旧哈希失效、披露日晚于判断基准日拒绝、价格刷新不动研究、实质异议双报告保留且出主榜、多地上市每证券估值、财务不足 INSUFFICIENT_DATA、空榜诚实展示、发布幂等、现有估值/趋势测试全部通过。

---

## 边界与声明

- 仅收录法定披露、交易所问询/回复、监管记录、公司正式 IR 与官方行业统计；公司自述只作为「公司说」，不当作独立事实。
- 研究与复核是追加式文件，任何 Agent 都不能覆盖或删除他人的研究；发布输出一律由 `engine.publish` 生成，不要手改。
- 存在实质分歧的公司移出主要推荐，但各方结论完整保留；绝不平均不同结论的估值。
- 本仓库不提供投资建议，不接入交易账户，不承诺任何收益；估值仅为假设下的研究快照。
