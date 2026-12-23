# QuantBee 静态站

需要 Node.js 20.9+、npm 和 Python 3.11+。从仓库根目录执行，先按 [根目录说明](../README.md) 补齐本地原件。不要用旧公开数据绕过复核：

```bash
# 首次安装 Python 依赖（建议在虚拟环境里）
python3 -m pip install -e '.[dev]'
python3 -m engine.records check && python3 -m engine.publish --check
python3 -m engine.publish && python3 -m engine.publish --web-status
cd web
npm ci
npm run build
npm run preview
```

打开 `http://localhost:4173/`。`npm run dev` 和 `npm run build` 都会先清理 `public/data/`，再运行 `engine.publish --web-status`，核验后才从 `../data/` 复制索引、公开档案和公司 JSON。验证失败或快照非当日时只复制诊断，不显示旧名单。跨 UTC 日需重新发布并构建。仅部署 `out/` 的内容到静态站点根路径，保留 `_next/` 下的资源、路由目录、JSON 和 `.txt` 文件。无需 Node 服务端，不要用 `file://` 直接打开 HTML。

- `/`：安全边际够 / 值得跟踪。每只证券最多出现一次，两条独立的论证并列，不合并估值。
- `/graham/`、`/buffett/`：账面 NCAV、正常化 FCFF / EV 线索，含覆盖、门槛、风险和排除明细，不代表研究结论。
- `/ledger/`（兼容 `/scans/`）：名册、阅读记录、缺件和真实断点。`/archive/` 仅回看历史扫描，不计已读。
- `/company/?id=000019.SZ`：经营机制、反面解释、逐证券定价与暂停理由、报表摘录、修订及复核。历史工具折叠保存。
- `/cases/`：16 家人工假设「毛估估」深度研究案例（含反面警示对照，不按安全边际推荐排序）。
- `/excellence/`：长期卓越候选与证据状态（无目标价、无综合评分）。
- `/tasks/`：开放研究任务清单。
- `/screen/`：数学初筛候选（`qb-quality-gate-v3` + `qb-dcf-v2`，仅供候选发现 · 非研究结论 · 非推荐）。
- `/universe/`：全市场目录（代码、名称、市场、行业、研究状态、质量闸门与分页）。
- `/trends/`：经营边际雷达（自由现金流剪刀差、营运资本占用率及增量 ROIC）。

估值和趋势来自 Python 引擎；前端只格式化数据，不另算估值。研究更新流程见 [AGENTS.md](../AGENTS.md)。

## 浏览器回归

构建后在 `web/` 里执行。Playwright 会复用 4173 端口上的静态预览，未启动则自动启动。首次安装 Chromium 时，Linux 若缺系统库可使用 `npx playwright install --with-deps chromium --only-shell`。

```bash
npm run typecheck
npx playwright install chromium --only-shell
npm run test:e2e
```

桌面、手机各执行一轮。翻页和证据跳转用浏览器拦截的临时响应覆盖，不创建公司档案、不访问外部披露站点。测试输出放在已忽略的 `.next/` 下。
