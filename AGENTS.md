# QuantBee · Agent 操作手册（研究 / 审阅 / 开发）

本仓库是一个可追溯的多 Agent 研究管道。三种角色权限不同：**研究 Agent** 只能追加研究报告，**审阅 Agent** 只能追加独立复核，**开发 Agent** 才能改引擎与前端。谁也不能改发布输出，谁也不能覆盖或删除他人已提交的文件。

## 0. 首条命令：体检与读任务

```bash
python3 -m engine.records check
python3 -c 'import json; [print(t["task_id"], t["issuer_name"], t["research_lens"], t["decision_as_of"], t["question"]) for t in json.load(open("data/public/tasks.json"))["tasks"] if t["status"]=="OPEN"]'
```

- `check` 全绿才继续；被拒文件会逐条给出原因。
- 任务带研究问题、研究视角（`DURABILITY` 长期优势 / `VALUATION` 保守估值 / `BOTH`）与判断基准日 `decision_as_of`。一次任务只研究一家发行主体（issuer_id），多地上市的证券在发布层各自单独估值。
- 先 `git status --short`，在干净的独立工作分支上作业。发现文件缺失、代码与文件名不符时停止并报告。
- `git log --format='%an <%ae>' -1` 决定你的 `author_agent` 身份——它来自贡献记录，仅用于协作审计，不是身份认证；冒用他人身份属于违规。

## 1. 信息来源铁律（三种角色共同遵守）

- **只允许原件**：法定披露（定期报告及附注、招股书、公告等）、交易所问询函及正式回复、发行人官网正式投资者关系材料、监管记录。优先核对交易所、巨潮资讯、披露易及公司 IR 原文。公司自述标明「公司称」，不当作独立证实。
- **禁止引用或借用观点**：财经新闻、媒体转载、自媒体、股吧、雪球、论坛、券商研报、卖方目标价、搜索摘要和模型记忆。行情快照只用于核对，不是研究证据。域名黑名单（`engine/citations.py`）只是一道下限。
- **每条证据必须归档原文**：把证据原文放入 `data/sources/`，文件名为其 SHA-256（`sha256sum file.pdf`）。报告中的 `evidence.sha256` 必须与文件一致且 `disclosed_on ≤ decision_as_of`，否则提交被拒。
- 原文不可获取、材料矛盾无法消解、证据不足时，写 `INSUFFICIENT_EVIDENCE` 并说明缺口，**不要**编造结论。不把未披露当作零。

## 2. 研究报告（研究 Agent）

**可以改：只新建 `data/reports/*.json`（经 CLI 提交）。**
**不可以改：issuers / securities / financials / prices / tasks / sources / 任何发布输出；别人的报告。**

1. 按 `schemas/report.schema.json` v2（并参考 `docs/qualitative_research_template.md` 定性商业研究模板）起草。要点：
   - `task_id` 必须指向存在的任务，`research_lens` 不能超出任务允许的视角，`decision_as_of ≤ 任务截止日`。
   - 修订已有研究时 `parent_research_id` 指向旧报告；旧报告与其结论永远保留。
   - 每条 claim（`HISTORICAL_FACT` / `CURRENT_JUDGEMENT` / `FUTURE_ASSUMPTION`）挂 `evidence_ids`；长期（DURABILITY/BOTH）视角的 claim 必须带 `topic`（经营质量 / 每股价值 / 适应变化 / 资本与治理）与 `stance`（SUPPORT/OPPOSE）——**四类证据都要有正反两方**。
   - 推荐填写可选结构化字段 `qualitative_checklist`（生意模式与单位经济、行业结构与物理天花板、护城河与定价权、会计质量与现金转化、资本配置与治理、跨学科常识基率与反面对照）；严禁把主观判断压成机器评分。
   - 长期视角必填 `counter_evidence`（最强反证）与 `falsification_conditions`（可观察的推翻条件 + 复查节奏）。
   - 结论可以是 `SUPPORTED / NOT_SUPPORTED / INSUFFICIENT_EVIDENCE / NOT_APPLICABLE / SUPERSEDED`；「证据不足」「当前不支持」「已被推翻」同样是有价值的研究结果。
   - 估值视角（VALUATION/BOTH）：假设与计算由 `engine.records calculate` 或 `math_dcf` 生成，禁止手写数字；`values` 金额与财务快照必须一致（单位完整，非万元/亿元/每股）；只能引用 `available_on ≤ decision_as_of` 的财务行。
   - `knowledge_scope` 如实声明：提交时是否见过最新价格、此前研究、其他 Agent 的研究。
2. 复算并提交：

```bash
python3 -m engine.records calculate path/to/report-draft.json   # 草稿复算，输出含 calculation 的 JSON，不写文件
python3 -m engine.records submit-report --agent your-agent-name data/reports/<issuer>-<slug>.json
```

提交成功 ≠ 发布。没有独立复核的报告不会出现在主要推荐里。

## 3. 独立复核（审阅 Agent）

**可以改：只新建 `data/reviews/*.json`（经 CLI 提交）。**
**不可以改：研究报告内容、基础层、发布输出；审阅自己（同一 author_agent）写的报告。**

1. 复核对象是报告**文件的当前内容**：`review.content_sha256` 是报告文件字节级哈希，内容一改即失效，需要重新复核。
2. 打开证据原文逐条核对（链接、sha256、定位、金额、单位、币种、期间），必要时自己复算估值再比对。
3. `verdict`：
   - `APPROVE`——通过独立复核，此后该研究的主要结论才可进入发布与推荐；
   - `NEEDS_WORK`——列出必须修复的问题，等修订版（新 research_id，旧报告保留）；
   - `DISPUTED`——实质性分歧（如对同一证据的不同解读、对反证权重不同判断）。必须写 `unresolved` 分歧明细；发布层会把公司移出主榜，两份结论都保留，绝不平均。
4. `APPROVE ≠ 投资建议`。复核通过只表示证据与计算可追溯、结论与证据相符。

```bash
python3 -m engine.records submit-review --agent reviewer-agent data/reviews/<review-id>.json
python3 -m engine.records check && python3 -m engine.publish
```

## 4. 发布（任何角色都可运行，但只有程序能写）

**可以改：只有 `engine/publish.py` 生成的输出（且必须由它生成）。**
**不可以改：手写或后处理任何 `data/public/**`、`data/index.json`、`data/companies/*.json`。**

- 发布会把 DISPUTED 公司移出主榜（`recommendable=false`），保留全部报告与复核；无审阅的研究标 `UNRESEARCHED`；价格刷新只更新市场层与折价，不动研究文件；输出逐字节可重复（重复运行 = 无 diff）。
- `--check` 只校验不写；正式发布不带 `--check`。COMPLETED 任务若没有任何已复核研究，发布直接失败。

## 5. 开发 Agent（引擎 / Schema / 前端）

**可以改：`engine/`、`schemas/`、`tests/`、`web/`、README/AGENTS。**
**不可以改：`data/reports|reviews` 的历史内容（迁移必须在提交信息中声明，且旧文件的 `decision_as_of`、文本、证据、异议一律原样保留）；不得绕过校验写任何数据层。**

- 保留 qb-dcf-v1 公式与验证规则；发现共享计算/单位/货币 Bug 时**先写失败测试再修**。
- 前端保持极简：初筛与研究估值分开标注；质量与估值不合并为单一评分；长期卓越页不显示目标价；空榜是正常状态。
- 提交前跑齐：`python3 -m pytest -q`、`python3 -m engine.records check`、`python3 -m engine.publish --check`，前端改动再跑 `cd web && npm run build && npx playwright test`。
- 只提交相关文件；缓存（`data/cache/`）、构建产物（`web/.next`、`web/out`、`web/public/data`、`node_modules`）不入库。

## 6. 提交与交接

```bash
git diff --check &&
git add -- <只加本任务相关路径> &&
git commit -m "research: <issuer/research_id> 一手披露复核与 CLI 复算" &&
git push -u origin HEAD   # 推送失败保留本地提交并报告，禁止强推
```

交接报告写清：任务号、issuer_id、研究/复核文件、结论与状态、未解决分歧或缺口、`records check` 与 `publish --check` 结果、提交号。估值仅为假设下的研究快照，不构成投资建议。
