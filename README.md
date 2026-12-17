# QuantBee · 量化蜂

**极简第一性原理版**：全市场数据底座 + 外部 Agent 自由接入研究 + 克制的人类前端。  
不做 LLM 调度器、不做多空投票、不做交易/回测，只做三件事：

1. **全市场数据底座**：把 A 股（沪深）与港股通公司的名录、行情、核心财报与数学估值快照沉淀为“一公司一 JSON”（`data/companies/{ticker}.json`），并汇总为 `data/index.json`。
2. **外部 Agent 自由接入**：仓库不内置任何付费大模型或调度器。外部 Agent（Claude Code、本地研究 Agent 等）`git clone` 后阅读 [`AGENTS.md`](./AGENTS.md)，就能看到公司池与数学初筛结果，只依据一手披露完成调研、调用仓库 Python 工具复算，再更新对应公司 JSON 并提交。
3. **给人类看的极简前端**：Next.js 静态导出，直接读取 `data/index.json` 与 `data/companies/*.json`，一眼看清哪些公司在变好、哪些好生意的保守现金流折现明显高于当前市值。

> 本仓库是研究工具与数据管道，**不构成任何投资建议**。所有估值数字都是假设的函数，不是目标价。

---

## 目录结构

```text
quantbee/
├── README.md
├── AGENTS.md                      # 写给外部 Agent 的操作手册与信息洁癖规范
├── pyproject.toml                 # pandas / numpy / akshare / jsonschema / pytest
├── schemas/
│   └── company.schema.json        # 唯一的公司档案与估值 JSON 校验规范
├── engine/
│   ├── sync_universe.py           # 拉取 A 股 + 港股通名录、行情、股本、核心财报（--limit、缓存、断点续跑、失败日志）
│   ├── math_dcf.py                # 经营趋势一阶导数、零增长 EPV、保守/基准 DCF、安全边际；JSON 进出、可被脚本调用
│   └── build_index.py             # 校验全部 company JSON（含禁用新闻域名检查）并生成 data/index.json
├── data/
│   ├── index.json                 # 全市场轻量索引（首页 / 目录 / Agent 快筛）
│   └── companies/                 # {ticker}.json，例如 600519.SH.json / 00700.HK.json
├── tests/
│   └── test_math_dcf.py           # 数学公式、趋势规则、schema、引用域名检查
└── web/                           # Next.js (App Router) + TypeScript + Tailwind，output: 'export'
    ├── package.json
    ├── next.config.mjs
    ├── scripts/copy-data.mjs      # 构建前把 data/ 同步到 web/public/data/
    └── src/
        ├── app/
        │   ├── page.tsx           # 首页：低估公司雷达（按安全边际排序；筛选 全部 / 阳光巨头 / 石头下金子 / 经营变好）
        │   ├── universe/page.tsx  # 全市场目录：搜索、按状态/行业/未入选原因筛选、分页
        │   ├── trends/page.tsx    # 经营边际雷达：IMPROVING 与 DETERIORATING
        │   └── company/page.tsx   # 单公司一页纸：/company?id=600519.SH（客户端读取静态 JSON，避免生成数千 HTML）
        └── components/
            └── CompanyTable.tsx   # 列表/筛选/分页客户端组件
```

`data/cache/`（原始抓取缓存与失败日志）与 `web/public/data/`（构建时同步产物）不提交入库。

---

## 最短启动

```bash
# 1) Python 环境（Python 3.11+；当前验收用 3.13）
python3 -m pip install -e ".[dev]"

# 2) 小样本抓取真实数据（默认会带上 600519.SH、00700.HK 等示例；--limit 控制最多写入多少家公司）
python3 -m engine.sync_universe --limit 20

# 3) 校验全部 JSON 并生成索引
python3 -m engine.build_index

# 4) 测试
python3 -m pytest -q

# 5) 前端构建与本地预览
cd web && npm install && npm run build
cd web && python3 -m http.server 4173 -d out
# 打开 http://localhost:4173/
```

- 首页：`/`
- 全市场目录：`/universe/`
- 经营边际雷达：`/trends/`
- 单公司一页纸：`/company/?id=600519.SH`（或 `/company/?id=00700.HK`）

> 前端构建前会自动把 `../data/index.json` 与 `../data/companies/*.json` 复制到 `web/public/data/`。  
> `data/companies/` 里有多少家公司都不会让构建变慢：`/company` 只有一个静态页面，靠查询参数 `?id=` 在浏览器端读取对应 JSON。

---

## 数据模型（`schemas/company.schema.json`）

每家公司一个 JSON，核心字段：

| 字段 | 含义 |
| --- | --- |
| `ticker` | 文本代码，保留前导零：`600519.SH` / `002832.SZ` / `00700.HK` |
| `name` / `sector` / `currency` | 公司名、行业、交易币种（列表页展示） |
| `market` | `A_SHARE`（沪深 A 股）或 `HK_CONNECT`（港股通） |
| `track` | `GIANT` 阳光下的巨头 / `STONE` 石头下隐形冠军 / `OTHER` |
| `is_financial_or_reit` | 银行、保险、券商、地产开发等为 `true` → `VALUATION_NOT_APPLICABLE`，不给 DCF 数字，只给原因 |
| `price` / `price_date` / `shares_outstanding` / `market_cap` | 最新价、日期、总股本、总市值；缺失写 `null`，绝不填零 |
| `marginal_trend` | `IMPROVING` / `STABLE` / `DETERIORATING` / `INSUFFICIENT_DATA`，由 `math_dcf.py` 按客观指标计算 |
| `trend_signals` | OCF−CapEx 剪刀差及其变化、营运资本占用率变化、增量 ROIC 等客观信号与阈值说明 |
| `discount_rate` | 现金流折现率（只用于现金流折现，不是“预期收益率”承诺） |
| `conservative_dcf` / `base_dcf` | 保守（零增长 EPV）/ 基准（温和增长，增长率必须小于折现率）股权价值（公司币种总额） |
| `margin_of_safety` | `1 − market_cap / conservative_dcf`；不适用或非正时写 `null` 并给 `valuation_reason` |
| `valuation_status` / `valuation_reason` | `OK` / `VALUATION_NOT_APPLICABLE` / `INSUFFICIENT_DATA` 及原因 |
| `valuation_inputs` | 可复算的全部输入与公式版本（正常化 EBIT/所有者收益、税率、D&A、维持性资本开支、净现金调整等） |
| `research_status` | `UNRESEARCHED` / `RESEARCHED` / `OUTDATED` |
| `updated_at` / `filing_period` | 研究更新时间与所依据财报期间 |
| `one_sentence_thesis` | 一句话低估逻辑（未研究时为空字符串） |
| `business_moat` | 商业模式与护城河：客户为何付钱、维持性资本开支多少 |
| `forensic_check` | 财务排雷：现金流含金量、应收存货、大股东占款/分红回购 |
| `kill_switch` | 最强反证 / 唯一死穴：什么事实出现会推翻判断 |
| `citations` | 一手证据列表：法定年报/季报附注、交易所问询/回复、官方 IR、监管记录；**严禁财经新闻、股吧、雪球与卖方目标价** |
| `data_quality` | 已知缺口、口径警告与数据来源说明 |

### 数学层硬性约定（`engine/math_dcf.py`）

- **零增长 EPV**：`NOPAT = 正常化 EBIT × (1 − 税率)`；`所有者收益 = NOPAT + D&A − 维持性资本开支`；`经营价值 = 所有者收益 / 折现率`；`股权价值 = 经营价值 + 可分配净现金/投资资产 − 有息负债 − 少数股东权益`。也可直接传入已算好的 `owner_earnings`（例如 OCF − CapEx 口径），此时在 `valuation_inputs` 中写明来源。
- **基准 DCF**：同一所有者收益按 `base_growth_rate` 永续增长，`base_dcf = OE × (1+g) / (r − g) + 净现金调整`；强制 `0 ≤ g < discount_rate − 0.5%`。
- **安全边际**：`margin_of_safety = 1 − market_cap / conservative_dcf`。`conservative_dcf ≤ 0`、市值缺失、或非企业估值口径时返回 `null` 与原因，不参与排序。
- **不适用行业**：`is_financial_or_reit = true` → `VALUATION_NOT_APPLICABLE`，不输出折现数字。
- **经营动力学（一阶导数）**：输入当年与上一年：
  - `ocf_capex_gap = OCF − CapEx`（自由现金流剪刀差）及其变化；
  - 营运资本（应收 + 存货 − 应付）占收入比的变化；
  - 增量 ROIC = `ΔEBIT × (1 − 税率) / Δ投入资本`（投入资本增加为正时）。
  - 规则透明：FCF 剪刀差扩大且营运资本不恶化、增量 ROIC 不低于折现率 → `IMPROVING`；剪刀差转负/收窄、营运资本占用上升、增量 ROIC 低于折现率等多项同时出现 → `DETERIORATING`；中间 → `STABLE`；缺两年数据 → `INSUFFICIENT_DATA`。

所有公式与阈值都在 `engine/math_dcf.py` 中，外部 Agent 与 `sync_universe.py` 调用同一个函数，**禁止模型口算后直接写数字**。

---

## 外部 Agent 快速接入（详版见 `AGENTS.md`）

```bash
# 1) 看初筛：高折价且尚未研究 / 经营正在变好
python3 - <<'PY'
import json
idx = json.load(open("data/index.json"))
for c in idx["companies"]:
    if c["research_status"] == "UNRESEARCHED" and ((c["margin_of_safety"] or -9) > 0.30 or c["marginal_trend"] == "IMPROVING"):
        print(c["ticker"], c["name"], c["margin_of_safety"], c["marginal_trend"])
PY

# 2) 用假设文件复算估值（JSON 进、JSON 出）
python3 -m engine.math_dcf --input assumptions.json

# 3) 调研后更新 data/companies/{ticker}.json（按 AGENTS.md 模板），校验并刷新索引
python3 -m engine.build_index
```

第一条“可直接复制运行”的调研命令见 `AGENTS.md` 第 0 节；它会把 `600519.SH` 的当前快照打印出来供外部 Agent 开始工作。

---

## 真实数据抓取（`engine/sync_universe.py`）

- **名录与通道**：上交所 A 股列表、深交所 A 股列表、上交所港股通标的证券名单（股票；ETF 等非股票品种不混入）。股票代码始终是文本，保留前导零。
- **行情**：交易所日行情接口（可用时）或公开行情源（新浪）；报价带时间与 `price_source`，过期/缺失在 `data_quality` 标记。
- **股本与市值**：上交所股本结构接口、深交所 A 股列表（`agzgb`，亿股）、港股按财报指标反推并标记 `shares_estimated` 警告；市值 = 价格 × 总股本（公司币种）。
- **核心财报**：A 股用 AKShare 的财务摘要（营收、归母净利润、经营现金流、每股企业自由现金流、息税前利润率、周转天数、ROIC 等）；港股用东财港股财务指标与现金流量表。抓取带磁盘缓存（`data/cache/`）、请求间隔、重试、断点状态与逐项失败日志（`data/cache/failures.jsonl`）。
- **`--limit`**：默认 30，限制写入/更新的公司数量，避免误抓数千条；`--limit 0` 表示不设上限（自行承担抓取时间与限流风险）。`--include` 可强制纳入指定 ticker。
- **已知口径限制（诚实披露）**：
  - 净现金/投资资产与有息负债暂未从资产负债表逐项扣除（统一保守按 0 处理，`data_quality` 中记录 `net_cash_excluded`）；外部 Agent 调研时应从年报附注补齐后调用 `math_dcf` 复算。
  - 港股 Capex 在公开财务接口里字段不全，当前取“购建无形资产及其他资产”与“折旧及摊销”的较大者作保守代理，并记录警告；研究版本应回到年报原文核对。
  - 市值使用行情快照，币种不做跨币种折算；港股公司以 HKD 报价、财报以人民币列报时，`market_cap` 使用 HKD，`conservative_dcf` 使用财报币种，此时**不计算安全边际**并给出 `currency_mismatch` 原因（需要人工补汇率后再算）。当前对这类公司保留 `currency` 字段与原币种数值，避免混币种误算。
- 数据仅供本地研究，再分发请遵循交易所与数据提供方条款。

---

## 前端页面

- **`/` 低估公司雷达**：默认按 `margin_of_safety` 从高到低；可切换“全部 / 阳光巨头 / 石头下金子 / 经营变好”，展示保守 DCF、基准 DCF、当前市值、折价率、趋势、研究状态与最强反证摘要。金融/地产显示“估值不适用”及原因，不给假数字。
- **`/universe/` 全市场目录**：搜索代码/名称，按市场、研究状态、行业、未入选/不适用原因筛选，分页。
- **`/trends/` 经营边际雷达**：分“变好（IMPROVING）”与“变差（DETERIORATING）”两栏，展示 OCF−CapEx 剪刀差、营运资本占用变化、增量 ROIC 等客观信号。
- **`/company/?id=600519.SH` 单公司一页纸**：基础信息、估值桥与假设、安全边际、护城河、财务排雷、死穴/最强反证、证据引用（可点击原文链接）、数据缺口。静态导出不生成每家公司 HTML，数千家公司也能 10 秒内构建完。

---

## 测试与校验

```bash
python3 -m pytest -q      # engine 数学、趋势规则、schema、引用域名、CLI
python3 -m engine.build_index   # 等价于全量 JSON 校验；有错误返回非 0
```

`build_index.py` 除 schema 校验外，还会拒绝新闻/自媒体/股吧/卖方域名引用（`is_banned_citation_url`），并检查引用 URL 必须是 http(s) 链接。

---

## 边界与声明

- 仅收录法定披露、交易所问询/回复、监管记录、公司正式 IR 与官方行业统计；公司自述只作为“公司说”，不当作独立事实。
- 任何外部 Agent 提交的修改都应只改自己研究过的公司 JSON 与必要的索引；`data/index.json` 由 `build_index.py` 生成，不要手改。
- 估值不是预测，安全边际不是收益保证；经营变差不等于卖出信号，未入选不等于不值得研究。
- 本仓库不提供投资建议，不接入交易账户，不承诺任何收益。
