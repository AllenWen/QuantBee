# QuantBee 静态站

## 浏览与部署（Node.js 20.9+、npm）

从完整仓库启动，无需 Python、研究依赖或 PDF。无需复制任何原件，也不要执行 `engine.publish` 来启动前端。

```bash
cd web
npm ci
npm run dev                     # 开发：http://localhost:3000/
# 或在 web/ 下构建、预览静态站：
npm run build
npm run preview                 # http://localhost:4173/
```

- `predev` 和 `prebuild` 自动执行 `npm run copy-data`。只读相邻的 `../data/index.json`、`../data/companies/`、`../data/public/`，不会访问研究输入、原件或联网拉数据。不要只检出 `web/` 子目录。部署平台从仓库根执行 `npm --prefix web ci && npm --prefix web run build`，输出目录 `web/out/`。
- `../data/public/release.json` 是引擎最后生成的发布回执。按相对路径升序对每个文件的 `<SHA-256>  <相对路径>\n` 求总 SHA-256（路径用 `/`、换行用 LF，不含回执自身）。核对数量、摘要及首页元数据后才替换 `public/data/`，原样提供回执为 `/data/status.json`。缺失、改动或混版会以非零退出码阻止构建；保留上次成功副本不等于本次成功。请取回同一次发布的公开目录，勿手改回执。
- 此检查只证明与受信任的 Git 快照一致，不重新验证原件或未发布的输入。研究维护者按[根目录流程](../README.md)执行 `engine.records check`、`engine.publish --check`、正式发布和 `engine.publish --web-status`，才可更新公开快照。
- 浏览器以原始 `as_of` 为准。离开发布日（UTC）自动显示历史提示，旧研究名单需主动展开。发布时就因行情过期而暂停的名单和因子不会被恢复。回执或数据请求失败时显示错误而非空名单。
- 仅将 `out/` 的**内容**整体部署到站点根路径，保留 `_next/`、路由目录、JSON 和 `.txt` 文件。建议 `/data/` 每次重新验证缓存。请用 HTTP(S) 访问，不能用 `file://` 打开 HTML。已有部署需要重新构建并替换旧版静态产物。

## 页面

- `/`：阅读进度、深挖问题与因子节选，以及安全边际够 / 值得跟踪。因子和初读不算入研究名单。每只证券最多入一张名单，两条论证并列，不合并估值。
- `/graham/`、`/buffett/`：账面 NCAV、正常化 FCFF / EV 线索，含覆盖、门槛、风险和排除明细，不代表研究结论。
- `/ledger/`（兼容 `/scans/`）：名册、阅读记录、缺件和真实断点。`/ledger/?view=leads` 直达深挖线索；`/archive/` 仅回看历史扫描，不计已读。
- `/company/?id=000019.SZ`：经营机制、反面解释、逐证券定价与暂停理由、报表摘录、修订及复核。历史工具折叠保存。
- `/cases/`：16 家人工假设「毛估估」深度研究案例（含反面警示对照，不按安全边际推荐排序）。
- `/excellence/`：长期卓越候选与证据状态（无目标价、无综合评分）。
- `/tasks/`：开放研究任务清单。
- `/screen/`：数学初筛候选（`qb-quality-gate-v3` + `qb-dcf-v2`，仅供候选发现 · 非研究结论 · 非推荐）。
- `/universe/`：全市场目录（代码、名称、市场、行业、研究状态、质量闸门与分页）。
- `/trends/`：经营边际雷达（自由现金流剪刀差、营运资本占用率及增量 ROIC）。

估值和趋势来自 Python 引擎；前端只格式化数据，不另算估值。研究更新流程见 [AGENTS.md](../AGENTS.md)。

## 回归测试

构建后在 `web/` 里执行。Playwright 会复用 4173 端口上的静态预览，未启动则自动启动。首次安装 Chromium 时，Linux 若缺系统库可使用 `npx playwright install --with-deps chromium --only-shell`。

```bash
npm run test:snapshot             # 仅 Node：无 Python/无原件，验证正常快照与多种损坏情形
npm run typecheck
npx playwright install chromium --only-shell
npx playwright test snapshot.spec.ts   # 仅 Node + 浏览器：对真实静态导出做跨日回看测试
npm run test:e2e                  # 完整套件额外需要 Python 和引擎依赖，生成临时研究样例
```

桌面、手机各执行一轮。翻页和证据跳转用浏览器拦截的临时响应覆盖，不创建公司档案、不访问外部披露站点。测试输出放在已忽略的 `.next/` 下。
