# QuantBee 静态站

需要 Node.js 20.9+、npm 和 Python 3.11+。从仓库根目录执行，使用已入库的档案即可，不必联网抓取行情：

```bash
# 首次安装 Python 依赖（建议在虚拟环境里）
python3 -m pip install -e '.[dev]'
python3 -m engine.publish --check
# 档案有变更时，先运行 python3 -m engine.publish 刷新公开输出
cd web
npm ci
npm run build
npm run preview
```

打开 `http://localhost:4173/`。`npm run dev` 和 `npm run build` 都会先清理 `public/data/`，再从 `../data/` 复制索引、公开档案和公司 JSON。仅部署 `out/` 的内容到静态站点根路径，保留 `_next/` 下的资源、路由目录、JSON 和 `.txt` 文件。无需 Node 服务端，不要用 `file://` 直接打开 HTML。

- `/`：定性研究优先首页（待核实商业发现线索与已复核发现严格分开、开放任务及层 B/层 A 二级入口）。
- `/scans/`：A→Z 发行主体翻查台账（快速略过原因、资料缺口、一手出处与续查断点）。
- `/cases/`：16 家人工假设「毛估估」深度研究案例（含反面警示对照，不按安全边际推荐排序）。
- `/excellence/`：长期卓越候选与证据状态（无目标价、无综合评分）。
- `/tasks/`：开放研究任务清单。
- `/screen/`：数学初筛候选（`qb-quality-gate-v3` + `qb-dcf-v2`，仅供候选发现 · 非研究结论 · 非推荐）。
- `/universe/`：全市场目录（代码、名称、市场、行业、研究状态、质量闸门与分页）。
- `/trends/`：经营边际雷达（自由现金流剪刀差、营运资本占用率及增量 ROIC）。
- `/company/?id=00700.HK`：公司一页纸（按查询参数读取档案，分层展示层 A 初筛、层 B 人工深度案例、层 C 已复核研究）。

估值和趋势来自 Python 引擎；前端只格式化数据，不另算估值。研究更新流程见 [AGENTS.md](../AGENTS.md)。

## 浏览器回归

构建后在 `web/` 里执行。Playwright 会复用 4173 端口上的静态预览，未启动则自动启动。首次安装 Chromium 时，Linux 若缺系统库可使用 `npx playwright install --with-deps chromium --only-shell`。

```bash
npm run typecheck
npx playwright install chromium --only-shell
npm run test:e2e
```

桌面、手机各执行一轮。翻页和证据跳转用浏览器拦截的临时响应覆盖，不创建公司档案、不访问外部披露站点。测试输出放在已忽略的 `.next/` 下。
