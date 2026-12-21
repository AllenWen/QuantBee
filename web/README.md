# QuantBee 静态站

需要 Node.js 20.9+、npm 和 Python 3.11+。从仓库根目录执行，使用已入库的档案即可，不必联网抓取行情：

```bash
# 首次安装 Python 依赖（建议在虚拟环境里）
python3 -m pip install -e '.[dev]'
python3 -m engine.build_index --check
# 档案有变更时，先运行 python3 -m engine.build_index 刷新索引
cd web
npm ci
npm run build
npm run preview
```

打开 `http://localhost:4173/`。`npm run dev` 和 `npm run build` 都会先清理 `public/data/`，再从 `../data/` 复制索引和公司 JSON。仅部署 `out/` 的内容到静态站点根路径，保留 `_next/` 下的资源、路由目录、JSON 和 `.txt` 文件。无需 Node 服务端，不要用 `file://` 直接打开 HTML。

- `/`：安全边际排序，空值排在最后。卡片只为当前页读取财年数据；紧凑列表只用索引。
- `/universe/`：代码、名称、市场、行业、研究状态、筛选原因和分页。
- `/trends/`：从索引分栏，按页取档案中的财报币种、剪刀差、营运资本及增量 ROIC。
- `/company/?id=00700.HK`：仅一个详情页模板，按查询参数读取对应档案，可打印或下载 JSON。

估值和趋势来自 Python 引擎；前端只格式化数据，不另算估值。研究更新流程见 [AGENTS.md](../AGENTS.md)。

## 浏览器回归

构建后在 `web/` 里执行。Playwright 会复用 4173 端口上的静态预览，未启动则自动启动。首次安装 Chromium 时，Linux 若缺系统库可使用 `npx playwright install --with-deps chromium --only-shell`。

```bash
npm run typecheck
npx playwright install chromium --only-shell
npm run test:e2e
```

桌面、手机各执行一轮。翻页和证据跳转用浏览器拦截的临时响应覆盖，不创建公司档案、不访问外部披露站点。测试输出放在已忽略的 `.next/` 下。
