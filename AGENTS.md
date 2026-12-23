# QuantBee · 协作手册

先区分角色，再操作。研究、独立审阅、资料归档和开发不是同一个权限。原件、阅读、财报与观点分层追加。**不覆盖、不删除他人记录，不假冒独立复核，不手改发布文件。** 名单政策与估值公式见 [README](README.md)。

只浏览已发布快照或只开发界面时，执行 `(cd web && npm ci && npm run dev)`，不需要恢复原件或运行发布器。详见 [前端说明](web/README.md)。下面的体检和原件要求适用于研究、归档、引擎和正式发布工作。

## 0. 先体检，再从真实断点续读

```bash
git status --short --branch
git log --format='%an <%ae>' -1
python3 -m engine.records check
python3 -m engine.publish --check
python3 -m engine.records plan --package p-0002
```

- 从干净的独立分支开始，核对贡献身份和本人 `--agent`。身份来自 Git 贡献记录，只供审计，不是认证。不能换个名字自审。
- 任一检查失败先停写并报告。缺 PDF 可只读执行 `python3 -m engine.archive inventory --gaps`、`python3 -m engine.records plan`、`python3 -m engine.publish --web-status`，转授权归档方。既不能用扫描标签冒充已读，也不能删旧报告、改旧摘要、把 COMPLETED 改回 OPEN 来消除错误。
- `plan` 不派活。先核对 `blocked=false`、`frozen=true`、`roster_version`、`register_sha256`、`decision_as_of`、包号与 `members`；看全局和包内最早断点。无参数列全部包。`--roster-version <完整摘要>` 用于回放。2026-12-23 首包已读，续包示例 `p-0002`；之后以命令实际返回为准。
- `issuer_id` 升序、50 家一包，A/H 只读一次，包间不得重叠。每一条事实必须来自人或外部研究 Agent 实际打开的原文，不能按市值、熟悉度、阈值或因子名次跳读。旧任务和 17 轮历史扫描不决定本轮游标。

## 1. 原文和角色边界

- 只用法定披露及附注、正式交易所文件及回复、监管记录、公司正式 IR。公司自述写「公司称」；客户、供应商等交叉证据必须是另一披露主体的一手材料。新闻、转述、社区、卖方观点、搜索摘要、模型记忆、行情或标准化快照不得作为研究证据。域名规则只是下限。
- **归档方**：按原始 PDF 字节和 SHA-256 核对，不重存。已引用文件由 `python3 -m engine.archive restore /path/to/sha-named-pdfs` 恢复；新件由 `python3 -m engine.archive add /path/to/original.pdf --sha256 <完整摘要>` 追加。PDF 仅在本地 `data/sources/`，不进 Git。新检出后的依赖清单由 `inventory` 从引用生成，不修改历史 manifest。文件一致不代表已读或财务事实正确。
- **登记维护方**：需要新版本时先核对本地官方 JSON 与日期，再运行 `python3 -m engine.identity --help` 所示入口。只按机构 ID 和有交易所证据的显式例外登记；不改旧证券或旧名册。两检通过、明确要开始新基准日时才用 `python3 -m engine.records freeze-roster --as-of YYYY-MM-DD`，不得把部分样本当成完整名册。日常续读不要重冻。
- **行情维护方**：只用 `engine.sync_universe --prices-only`，限定包可加 `--package`。只追加，不以价格刷新改证据、进度或研究结论。异常股本、主体、汇率和停牌留待查明。

## 2. 逐家阅读、补录和事项（获授权的对应贡献者）

所有草稿放在输入目录**以外**。按 schema 填完整 JSON，经 CLI 校验后才进入库。`submit-reading`、`submit-statement`、`submit-event` 可各接多个草稿，先全批校验再追加；同 ID 同内容可重放，修正用新 ID。写入异常后先体检，不能直接改 JSON。

```bash
python3 -m engine.records submit-reading   --agent "$AGENT" /path/to/rd-*.json
python3 -m engine.records submit-statement --agent "$AGENT" /path/to/fs-*.json
python3 -m engine.records submit-event     --agent "$AGENT" /path/to/event-*.json
python3 -m engine.records check && python3 -m engine.publish --check
```

- `schemas/reading.schema.json`：每家绑定名册、包、基准日、实际阅读日、原件、定位和具体事实。用平实语言写一笔生意如何赚钱、容易看错的地方，及该公司特有的略过/深挖理由。`SKIP` / `DEEP_DIVE` 才计已读；`NEEDS_SOURCE` 用空 `source` 与 `fact` 并写缺口，留在待补队列。后续 `parent_reading_id` 指向最新一条。`data/readings/rd-000019-sz-20261223.json` 是一份实际初读记录，不是批量模板。
- `schemas/source.schema.json`：披露人、原链接、SHA-256、期间、披露日、页码/附注、币种及单位可回查。不得晚于基准日。同一 PDF 可引多个定位，但不能换主体、变日期或伪装成独立佐证。
- `schemas/statement.schema.json`：只摘录已核实合并年报 `CONSOLIDATED_FY`。`values` 与 `locators` 键一一对应。金额按原单位，税率用小数、股数按股。未披露就缺项，不能填零。重列或修订用新 ID、真实 `available_on` 和完整当版字段，不覆盖或提前套用。现金流、归母/合并净利、少数权益、租赁、受限和超额现金不得混淆。`cycle_peak=null` 表示未知。
- `schemas/event.schema.json`：新财报、重大事项、股本变化按主体；停复牌按证券。正式股本变更公告可登记变更后 `total_shares`（整司普通股数），须与变更后行情一致。复牌须有新报价。缺来源不自造公告。

## 3. 新路线报告（研究者）

只能经 `submit-report` 新建 `data/reports/*.json`；不得写复核、基础档案、原件或输出。`schemas/route_report.schema.json` v3.0 绑定当前发行主体的 `DEEP_DIVE` 阅读记录，不依赖点名任务。

- 每份只论证 `GRAHAM` 或 `BUFFETT`。写清产品、使用者、采购人、付款人、选择动机、一单位现金、增量成本、普通股所得。竞争机制、另一种解释及区分证据不是同一句话。每项挂 `evidence_ids`，区分事实、自述、判断与假设，交代已知范围和待验证项。不要把比率变成评分。
- 解释低估理由、为什么值得等、最强反证、下行情景、敏感假设和可观察的撤回条件。回收路线还要说明回款、存货、受限、优先索偿、兑现路径、等待成本、最大折损。复利路线要拆存量和新增、维持和成长支出、再投资回报、周期和现价要求。数值只用判断日已可用、原文定位完全相符的摘录。估不准就写证据不足和原因：`reliability=SENSITIVE`、`assumptions=null`、`statement_ids=[]`、`calculation=null`，不硬填区间。
- `decision_as_of ≤ created_on ≤ expires_on`，有效期自判断日起最多 365 天。修订用新 `research_id`，`parent_research_id` 指本主体该路线最新版，说明如何处理原反证、异议及新披露。实际引用新增事件材料，不能只平移日期。既有报告、争议和摘要原样保留。

```bash
# calculate 仅输出 calculation 块；草稿中的此字段可为 null。写入正式文件的是 submit-report。
python3 -m engine.records calculate /path/to/draft.json > /tmp/qb-calc.json
python3 - /path/to/draft.json /tmp/qb-calc.json /tmp/qb-report.json <<'PY'
import sys
from pathlib import Path
from engine.records import encode, read
src, calc, dst = map(Path, sys.argv[1:])
dst.write_bytes(encode({**read(src), 'calculation': read(calc)}))
PY
python3 -m engine.records submit-report --agent "$AGENT" /tmp/qb-report.json
```

## 4. 独立复核（另一名审阅者）

只可经 `submit-review` 新建 `data/reviews/*.json`。`schemas/route_review.schema.json`：绑定实际提交文件的 `content_sha256`，不是草稿摘要。重开每份 PDF，逐件核对披露人、日期、页码、单位、期间与币种，独立重录金额、检查关键假设、复算、最强反证和公司特有性，写下理由。不可复制作者输出冒充核验。

- `APPROVE` 须五项全部通过、重录及复算相符且没有未决分歧；`NEEDS_WORK` 和 `DISPUTED` 必须具体写明 `unresolved`。批准不是投资建议。新版本另审，不能用旧批准或投票覆盖争议。
- 兼容 v2 任务仍用 `schemas/{task,report,review}.schema.json` 原校验和 [定性模板](docs/qualitative_research_template.md)。四类长期主题正反事实、任务视角、原基准日和原哈希约束不放宽。不得自动转成 v3。

```bash
python3 -m engine.records submit-review --agent "$REVIEWER" /path/to/review.json
```

## 5. 开发、发布与交接

开发者改 `engine/`、`schemas/`、`tests/`、`web/` 和文档；不要改历史研究输入。共享计算、单位或汇率错误先写失败测试再修。保留 `qb-dcf-v1`、旧模型与校验。界面分开研究与财务线索，允许空榜，长期卓越不显示目标价。合成样例只用临时目录与浏览器内存拦截，不能进正式输出。

```bash
python3 -m pytest -q
python3 -m engine.records check && python3 -m engine.publish --check
# 只有以上通过后才可正式发布；只有此程序可写 data/index.json、data/companies/、data/public/
python3 -m engine.publish && python3 -m engine.publish --web-status
(cd web && npm run test:snapshot && npm run typecheck && npm run build && npx playwright test)
git diff --check
# git add -- <只列本次相关路径>，再 git diff --cached --check
git commit -m '类型: 简述本次改动和依据'
git push -u origin HEAD    # 失败保留本地提交并报告，禁止强推
```

`--check` 和 `--web-status` 均只读。提交公开快照时，必须同时提交发布器生成的 `data/public/release.json` 及其绑定的全部变动文件。不要把前端复制成功当作原件核验通过，不在失败时手改结果。提交不得包含 PDF、缓存、依赖、测试或前端构建产物。交接列出任务或名册版本与包号、实际进度、最早缺口、主体及记录 ID、证据与复核状态、未决问题、两检与测试结果、提交号和推送结果。估值仅为假设下的研究快照，不构成投资建议。
