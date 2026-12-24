# QuantBee · 量化蜂

把**读过原件**、**出现财务线索**和**有独立复核的研究结论**分开记录。同一发行主体只读一次；同一公司的各上市证券，按各自价格、币种、汇率和交易状态分别判断。没有自动派活、评分、交易或收益承诺。

## 只看网站（新检出）

只需 Node.js 20.9+ 和 npm。保留仓库里的 `data/` 与 `web/` 相邻，**无需 Python、PDF 或重新发布研究**。

```bash
cd web
npm ci
npm run dev                    # http://localhost:3000/
# 或：npm run build && npm run preview   # http://localhost:4173/
```

首页会显示实际阅读进度、深挖问题和因子数据。两张独立复核名单可以为空。跨 UTC 日仍可查阅原快照，页面会显示日期和回看提示，不会把过去的价格或名单当作当日结论。

## 从哪里看

| 页面 | 公开文件（相对 `data/`） | 回答的问题 |
| --- | --- | --- |
| `/` | `public/research.json` | 经复核的哪一条论证在快照价格留出足够余地？哪些还值得等？另列台账和因子榜节选（`preview`），不计入名单。 |
| `/company/?id=000019.SZ` | `companies/{ticker}.json` → `public/companies/{issuer_id}.json` 的 `dossier` | 谁付钱、为何不换、最可能看错什么、普通股东能得到什么？可展开原文、分项、假设、修订与独立复核。 |
| `/graham/`、`/buffett/` | `public/graham.json`、`public/buffett.json` | 两张互不加权的财务线索榜。包括原值、口径、风险及每只未入榜证券的原因。 |
| `/ledger/`（兼容 `/scans/`） | `public/ledger.json` | 哪些主体真正读过，哪家尚未核验；查看深挖线索、略过理由、待补原文和包内断点。 |
| 资料库 | `index.json`、`public/{scans,tasks}.json`、档案中的旧字段 | `/archive/` 旧标签与断点；`/cases/` 人工假设；`/screen/` 原数学初筛；`/excellence/` 长期证据；`/trends/`、`/tasks/`、`/universe/`。不作为新名单的入场券。 |

**名册基准 2026-12-23，行情快照标记 2026-12-24**。本库 5,680 家主体、5,891 只证券（沪深 A 股 5,223 只、港股通 668 只）均有当次报价记录和初筛归类，不等于实时全市场或全部可定价。盘中记录不是收盘价，也不用于回填基准日判断。5,753 只通过市场资料检查，138 只仍有交易状态、股本、币种等问题。

正式原文初读到 `p-0003`：150 家（158 只证券），68 条待深挖、82 条暂略过，尚余 5,530 家。`p-0004` 从 `000558-sz` 天府文旅开始。26 家有 33 份合并年报摘录（含原报与重列）；格雷厄姆榜 9 只，均不低于 1 倍 NCAV；巴菲特榜尚无一家字段齐备。没有已独立复核的新路线估值，两张研究名单均为空。**空榜不是对全市场的判断。** 数学初筛、机器定位、历史 17 轮扫描、13 个任务、10 份研究和 9 份复核不能充当本轮原文初读或新批准。

## 研究维护者：安装、还原和正式发布

Python 3.11+（POSIX），Node 20.9+。在仓库根目录运行：

```bash
python3 -m pip install -e '.[dev]'
python3 -m engine.records check
python3 -m engine.archive inventory --gaps  # 输出 [] 才表示没有已引用原件缺口
```

**Git 不携带 PDF。** 新检出缺少原件时，研究侧 `check` 应失败，不能跳过校验、改摘要或拿前端构建成功顶替研究校验。`python3 -m engine.archive inventory` 离线反查报告、阅读、补录及事项引用，按摘要列出标题、原网址、引用路径与状态；不是把历史 `data/sources/manifest.json` 当成现存文件。授权归档方把原始字节按 `<SHA-256>.pdf` 放在独立目录，执行：

```bash
python3 -m engine.archive restore /path/to/authorized-archive    # 可接多个本地目录
```

先验全部缺件的 PDF 头和摘要，再仅追加 `data/sources/` 中缺失的文件。已在库但摘要冲突会停止，交归档方核对。既不联网也不产生阅读进度。上述快照实际依赖 166 个不同的原件，含原有研究所需的 11 个。恢复后执行：

```bash
python3 -m engine.records check && python3 -m engine.publish --check && python3 -m engine.publish
python3 -m engine.publish --web-status        # 只读核对已发布文件与重算结果
python3 -m engine.records plan --package p-0004
python3 -m pytest -q
cd web
npm ci
npm run test:snapshot && npm run typecheck && npm run build
npx playwright install chromium --only-shell  # 首次准备浏览器时执行
npx playwright test
npm run preview                              # http://localhost:4173/
```

- `engine.publish` 是公开 JSON 的唯一写入者。`--check` 在内存预演。正式发布最后写入 `data/public/release.json`（发布时状态、日期、文件数及 SHA-256 总摘要）。将回执与同次发布的 `data/index.json`、`data/companies/`、`data/public/` 一起提交。禁止手改回执或发布文件。
- `--web-status` 仅供研究侧重算核验：同日比对全部公开文件和回执。旧核验日为 `STALE` 并附诊断，缺原件、输入被拒、同日文件损坏或输出不同步为 `FAILED`。同日发布时行情本身已过期的快照也标 `STALE`，但无错误，定价保持暂停。
- 前端只核对提交中公开文件与回执的一致性。缺文件或混版将导致构建失败。**完整性校验不等于重新核验研究输入，也不证明当前行情有效。** 如需新的判断日，由研究侧核验、正式发布，再构建部署。详见 [web/README.md](web/README.md)。

## 从名册到研究

1. **身份**：`engine.identity` 只核对本库已有证券，用归档的巨潮 A/H `orgId` 而非简称、行情或股数归并，A 股 ID 优先。2026-12-23 共 210 组 A/H，另有交易所明确配对的临时柜台。旧 `issuer_map.json` 与物理档案不改，当前归属从登记版本解析；拆分主体不继承错误的财务。CDR、临时旧柜台不按普通股定价。登记表和原始 JSON 见 `data/identity/`。
2. **冻结与续接**：`engine.reading` 对完整 `issuer_id` 升序列、基准日、身份登记摘要和包大小做版本摘要。每包 50 家，末包可不足。`records plan [--package p-0004] [--roster-version <摘要>]` 只读，列出区间、成员、代码、状态和最早未完成主体；补洞优先，不能凭最后处理的 ID 跳过。`blocked` 为真时不能据此提交。已冻结的库不用重冻或重新采样。
3. **原文**：阅读记录必须有具体事实、略过或深挖理由，引用要有披露主体、可用日期、期间、定位、单位、币种和归档摘要。公司自述标「公司称」。`NEEDS_SOURCE` 不计数。补录只用合并年报，逐项定位；同一财年按 `available_on` 选当时最新整份，不跨版本拼字段。详见 [AGENTS.md](AGENTS.md)。
4. **论证与复核**：v3 报告绑定正式的 `DEEP_DIVE`，每份只写一条路线。用 `records calculate` 生成 `calculation` 块。修订须指向本主体本路线的最新父版本。新版本未审时不回退使用旧批准。独立审阅人重核每个来源、金额与复算，按报告文件字节摘要绑定。程序校验一致性，不代替开卷或独立判断。
5. **仅行情更新**：`python3 -m engine.sync_universe --prices-only` 为已有证券追加当日行情；可加 `--package p-0004` 限定范围，或 `--missing-fx` 只重取缺汇率主体的全部柜台。成交不明、无同日数据或 FX 缺失时不虚构可交易状态、价格日期或换汇值。不会推进阅读或改报告。冻结库拒绝旧采样、`--refresh-shares` 等覆盖式刷新。重大公告、新财报、股本变化、停复牌须另用 `submit-event` 登记；系统不保证自动发现未入库公告。

## 两条研究路线与现价判断

研究假设、计算、复核、行情分开。以下规则由 `engine/routes.py` 和 `engine/boards.py` 执行，网页不另算估值。

- **格雷厄姆 · `qb-realization-v1`**：一期普通股 NCAV，扣除不重叠的应收、存货、受限资金、其他流动资产折损，再扣税费、处置成本和等待期消耗。非负剩余按普通股实际分配比例与等待年数折现。须解释兑现路径、最大折损和等待代价；不要求强护城河。不能直接拿账面 NCAV 当可收回价值。
- **巴菲特 · `qb-compound-v1`**：连续 3/5/7/9 年经营现金流扣维持支出、成长支出和非普通股现金；总额中位数与每股中位数乘末年稀释股数取低。调整起始现金后推演五年，第六年起零增长折现。须解释新旧客户、再投资回报、跨周期依据及竞争机制；优势弱或不确定不能支持该路线。此处是**普通股现金**，不是因子榜的企业现金流。
- **准入 · `qb-admission-v1`**：每条路线独立要求 `SUPPORTED`、可估、最新有效、独立 `APPROVE` 且无未决问题。区间下限须为正，上限不得超过下限两倍；敏感时不报伪精确数字。同一报告 `DISPUTED > NEEDS_WORK > APPROVE`。一条路线暂停不借用另一条结论。主体层既有实质争议也会暂停。两条均有效则并列，不平均。
- **按证券重定价**：`F` 为 1 单位财报币种兑报价币种，`N` 为发行主体总普通股数。每股下限 `L = 整司普通股保守现值 × F / N`，折价 `1 − 现价 / L`。用未显示舍入的金额交叉相乘，现价 **≤ 0.70 × L** 即达标，等号计入。至少一条达标进「安全边际够」，有有效论证但都未达标进「值得跟踪」，无有效路线则两边都不进。两名单互斥，每只证券仅一行。复看价是复查提示，不是目标价。
- **暂停**：研究最长 365 天，报价最长 3 天，汇率最长 5 天，年报期末距核验日不超过 550 天。停牌、交易状态未知、未核实的整司股本或币种冲突不能定价。挂牌分额和市值倒推数不用作整司分母。股本变化须重审；正式变更后股数可取代无日期的旧主档值，但不能覆盖冲突行情。新财报、重大事项须实质回应并重新复核，单改截止日不算。

## 两张因子榜：线索，不是荐股

`engine/factors.py` 只用有原文定位的合并年报及有效市场数据。缺数不填零，金融、地产和 REIT 不套用本版一般企业模型。单列财务字段覆盖（家）与可定价覆盖（只）。每只证券必须在排序或排除明细中出现一次；排除主类为缺数据、不适用、口径异常、未达门槛、暂停，详看全部理由。

- **`qb-ncav-v1`**：`NCAV = 流动资产 − 全部负债 − 负债外优先索偿（含少数权益）`；只计正值，合并净利和 OCF 也须齐备。按 `现价 × N / (NCAV × F)` 升序，严格低于 1 倍、2/3 倍分别标记。单列亏损、现金流出与限制等风险。
- **`qb-fcff-v1`**：连续三年 `ROIC = 经营 EBIT × (1 − 税率) / 平均投入资本` 中位数 ≥ 12%，三年累计 OCF / 正的累计合并净利 ≥ 90%，最新含租赁有息债务 / 正总权益 ≤ 80%。用 `税后经营 EBIT + 折旧摊销 − 全部资本支出 − max(经营营运资金增量, 0)` 排除暂时释放，另列未调 FCFF。按三年正常化 FCFF 中位数 / `EV` 降序，`EV = 现价 × N / F + 含租赁有息债务 + 优先股 + 少数权益 − 可用超额现金`，EV 须为正。标明周期高点、资金释放等风险，不拿 ROE、归母利润或现金余额替代缺项。

## 历史方法（仅兼容与回看）

下列规则只解释原有输入、历史展示和旧模型测试。它们不替代上面的归档、复核、股本、时效与入选规则。

### 商业质量前置闸门与初筛护栏（层 A · 数学初筛，不是研究结论）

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

### 历史估值公式并存：`qb-dcf-v1` 与 `qb-build-v1`

- **`qb-dcf-v1`（保留不变）**：零增长 EPV（`OE / r + 净现金`）与基准永续增长 DCF（`OE × (1+g) / (r−g) + 净现金`，要求 `0 ≤ g ≤ r − 0.5%`），用于全市场初筛与现金流稳态型研究。
- **`qb-build-v1`（新增多年度分部/存量模型，`assumptions.method = "segmented_build"`）**：适用多业务拆分、装机量与存量维保年金、以及显式终局倍数（如 10 年预测 + 终局 PE）分析。
  - **分部模式**：`unit_economics`（`market_units × market_share × unit_price`）、`installed_base`（期初在网数 + 新增 − 退役 × 付费比例 × 单台年费）、`revenue_growth`（基期收入 + 逐年增速）、`revenue_schedule`（逐年显式收入），配合各分部 `net_margin` 与 `fcf_conversion`。
  - **终局估值**：`terminal.method` 显式二选一：`terminal_multiple`（`metric ∈ {net_profit, fcf}` × `multiple`）或 `perpetual_growth`（`metric × (1+g) / (r−g)`）。
  - **边界护栏**：折现率 `<= 0` 或 `> 1`、任意预测年利润或终局指标 `<= 0`、异币种缺少 `fx_rate`、或有现价但缺失 `total_shares` 时，一律返回 `INSUFFICIENT_DATA`（不猜测、不跨币种比较）。
  - **复算与审计**：研究报告草稿通过 `engine.records calculate` 生成 `calculation` 块，`audit_report` 与独立复核均会逐年、逐项校验与引擎复算完全一致，禁止手写估值数字。

---

### v2 任务制研究流程

```text
任务(data/tasks) → 研究报告(data/reports, 作者=研究Agent)
                  → 独立复核(data/reviews, 审阅者≠作者, content_sha256 绑定)
                  → engine.records check → engine.publish
```

- **研究报告（v2）**：`task_id` 绑定任务、`research_lens ∈ {DURABILITY, VALUATION, BOTH}`、`decision_as_of ≤ 任务截止日`；每条 claim（历史事实/当前判断/未来假设）必须挂证据 id；证据 = `doc_type + url + sha256(对应 data/sources/{sha256} 原文) + disclosed_on(≤ decision_as_of) + locator`；实质性长期结论必须覆盖四类证据且每类同时有支持与相反事实，做不到就写 `INSUFFICIENT_EVIDENCE` 并说明缺口；估值视角的计算由引擎复算，禁止手写数字。
- **独立复核（v2）**：`reviewer_agent ≠ author_agent`；`content_sha256` 是被审阅报告文件的哈希，内容一改即失效；`verdict ∈ {APPROVE, NEEDS_WORK, DISPUTED}`，DISPUTED 必须写未解决分歧；无 APPROVE 的研究不出现在主要推荐里。
- **发布（engine.publish）**：`research_status = DISPUTED > RESEARCHED > UNRESEARCHED`；DISPUTED 公司 `recommendable=false`，移出主榜但全部报告保留；研究估值数字冻结自研究文件（财报币种），发布只按当前价格与汇率重算折价；价格刷新不动研究文件；金融/REIT → `VALUATION_NOT_APPLICABLE`；无任何输入时诚实空榜。

### 长期卓越方向（独立证据状态）

- 状态机：`CANDIDATE → EVIDENCE_SUPPORTED / DISPUTED / FALSIFIED / OUTDATED / INSUFFICIENT_DATA`（另有 `NOT_APPLICABLE / NOT_TRACKED`），由程序按最新已复核 DURABILITY 研究推导，见 `index.companies[].excellence_status` 与 `public/companies/*.json` 的 `excellence` 块。
- 每份长期研究必须给四类证据（`OPERATING_QUALITY / PER_SHARE_VALUE / ADAPTATION / CAPITAL_GOVERNANCE`）的正反两方 claim，并单独给最强反证（`counter_evidence`）与推翻条件（`falsification_conditions`）。知名公司不跳过反方审查。
- 前端 `/excellence/` 只展示证据状态与最强正反事实，不显示目标价、星级或综合分。

估值是特定假设下的研究快照，不构成投资建议。
