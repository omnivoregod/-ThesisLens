# ThesisLens · AI 投资研究助手

面向希望系统验证投资判断的个人投资者。输入自然语言命题，确认标的、财年和可编辑的子问题，再用真实财务数据与原文查找正反证据。工作台保留来源、计算、证据差异、重新验证条件与历史研究。

## 本地运行

```powershell
# 在 ThesisLens 项目根目录运行
if (-not (Test-Path .venv\Scripts\python.exe)) { python -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn thesislens.app:app --app-dir src --host 127.0.0.1 --port 8765
```

访问 [http://127.0.0.1:8765](http://127.0.0.1:8765/)。当前只有一个 Python 服务，前端无需构建。已有 `.env` 可以继续使用。新环境可参考 `.env.example`，项目根目录 `.env` 由 Git 忽略。环境变量优先。

| 变量 | 用途 |
|---|---|
| `HITHINK_FINANCE_API_KEY` | 真实扶摇请求，按确认的子问题获取必要字段。 |
| `LLM_API_KEY`、`LLM_BASE_URL`、`LLM_MODEL` | 可选的 OpenAI-compatible 服务。服务端对 Base URL 追加 `/chat/completions`，例如 Base URL 以 `/v1` 结尾。缺失或调用失败时使用本地规则，界面注明状态。 |
| `IFIND_MCP_ENABLED`、`IFIND_MCP_TOKEN`、`IFIND_MCP_URL` | 本机直连需显式设 `IFIND_MCP_ENABLED=1`。缺省关闭。URL 留空时使用官方地址，令牌按原值发送至 `Authorization`。 |
| `THESISLENS_PUBLIC` | 公开部署时在服务环境设为 `1`。强制关闭 iFinD，采用访客历史隔离和公开限额。 |
| `PORT` | 容器监听端口。默认 `8765`，部署平台可覆盖。 |

本地历史写入 `artifacts/research.sqlite3`。本机使用 iFinD 建议直接运行上述 Python 服务。镜像默认开启公开模式。仅在本机做 HTTP 容器试跑时，可先运行 `docker build -t thesislens .`，再运行 `docker run --rm --env-file .env -e THESISLENS_PUBLIC=0 -e IFIND_MCP_ENABLED=0 -p 127.0.0.1:8765:8765 thesislens`。

## 一键案例

1. 点击「载入案例和年报」，或直接输入贵州茅台 2025 年盈利质量及主营归因命题。标的与财年匹配时会自动关联已有年报。
2. 分别确认事实变化和原因归因。需要判断「明显」时可编辑判断依据，并在具体指标的高级选项中填写适用幅度。
3. 点击「开始验证」，查看分命题结论和年度指标图。完整证据矩阵中可打开扶摇字段说明或定位到年报原文页码。保存后可从「我的研究」打开、修订或重新验证。

案例使用[上交所披露的贵州茅台 2025 年报](https://big5.sse.com.cn/site/cht/www.sse.com.cn/disclosure/listedinfo/announcement/c/new/2026-04-17/600519_20260417_9QS4.pdf)。服务按需下载并校验该版本，支持手动上传官方年报。上传文件会校验封面标的与报告期，用户可从证据详情查看文件名和页码。配置模型后，服务会发送命题、必要的财务比较数据及原文片段。

## 数据与判断边界

- 首版验证同一 A 股上市公司的可比较年度盈利质量与基本面。历史估值、同业比较、单季度口径和无法取得的证据会标为「无法验证」。
- 配置模型后，一次调用生成可编辑的研究计划，另一次调用根据已获取的证据生成综合判断、冲突解释和复核条件。数值、计算、证据引用和关键缺口约束由 Python 校验。页面分别标明真实模型、本地规则或两者混用。
- 现金流走弱等信号可检验，主营业务利润归因需要分部收入、成本、费用至合并利润的量化桥接。公司披露的解释单独标注。
- iFinD 初始化和工具发现已验证，贵州茅台案例实际验收了 `search_notice`。`get_security_indicators` 与 `search_news` 仍为未做真实数据验收的入口。公告片段注明来源，只有正式披露域名的链接经 PDF 封面核对后才作为原文。未核实单位或口径的指标不进入数值结论。
- iFinD 检索片段不发往模型服务，试用数据和相关历史限本机直连。公开实例保持 iFinD 关闭。公开展示前需确认扶摇数据展示、年报片段引用及模型服务的数据处理权限。
- PDF 支持含文字层的年报及可校验的主要财务表格，尚无 OCR。上传原文件不进入数据库，重开保存记录后可重新上传补充材料。
- 研究结果仅用于证据核验。产品不提供买卖指令、确定性涨跌预测、收益承诺、账户或后台监控。

## 公开演示部署

建议使用 **Render 的 Docker Web Service**。同一个容器提供 FastAPI 和静态页面，可用免费实例进行短期评审。免费实例空闲会休眠，重新启动、重新部署或休眠后 SQLite 历史可能清空。正式部署前确认这一限制适合评审。 [Render Web 服务](https://render.com/docs/web-services) · [免费实例限制](https://render.com/docs/free)

1. 将审阅通过的源码提交到自己拥有的 GitHub 仓库。可以用私有仓库连接 Render。在仓库初始化后按下方清单显式暂存，并检查 `git diff --cached --name-only` 和已提交历史。
2. 在 Render 连接仓库并创建 **Docker Web Service**，选一个实例。健康检查路径填 `/healthz`，使用 Dockerfile 的启动命令和平台注入的 `PORT`。 [Render Docker 说明](https://render.com/docs/docker)
3. 在服务端环境逐项设置 `THESISLENS_PUBLIC=1`、`IFIND_MCP_ENABLED=0`、具备评审展示授权的 `HITHINK_FINANCE_API_KEY`，以及 `LLM_API_KEY`、`LLM_BASE_URL`、`LLM_MODEL`。不要导入本机 `.env`，不要配置 iFinD 试用令牌。 [Render 环境变量与密钥](https://render.com/docs/configure-environment-variables)
4. 上线后检查 HTTPS 首页、静态资源和 `/healthz`。用两个浏览器会话完成一次研究与保存，确认彼此不可访问。再确认云端能访问扶摇、模型和官方年报，最后分享评审链接。

公开实例用 `Secure`、`HttpOnly`、`SameSite=Strict` 的浏览器 Cookie 隔离列表、详情和保存操作。更换浏览器或清除 Cookie 后无法找回原记录。公开模式只读取已登记的官方年报，手动 PDF 上传限本机且上限 20 MiB。昂贵接口共用每浏览器每 10 分钟 8 次、每实例滚动 24 小时 80 次及同时 2 项运行的限额。限额随进程重启重置，如需硬性的费用上限，请在数据和模型账户设置配额。

```powershell
git add -- .gitignore .dockerignore .env.example Dockerfile requirements.txt README.md pytest.ini src web scripts tests docs
git diff --cached --name-only
```

提交清单中不应出现 `.env`、`artifacts/`、SQLite、PDF、日志、浏览器截图或已下载的受限响应。现有仓库如曾发布过密钥，需要处理 Git 历史并轮换凭据。现有实测及本轮检查记录见 [AI 使用与验证记录](docs/AI_USAGE.md)。
