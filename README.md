# ThesisLens · AI 投资研究助手

[公开产品](https://thesislens.onrender.com/) · [GitHub 源码](https://github.com/omnivoregod/-ThesisLens) · [招聘测试提交索引](submission/SUBMISSION.md)

ThesisLens 面向手里已有投资判断、希望系统查证的个人投资者与研究初学者。它将自然语言命题拆成可编辑的子问题，按确认后的计划查找支持、反对和无法验证的证据，并说明哪些信息会改变当前判断。

## 产品设计与主要功能

- **先确认再检索。** 输入命题后确认标的、财年、比较基准和判断依据。复合命题分别处理事实变化和原因归因，证据矩阵沿用确认后的子问题 ID 与验证方向。
- **给每个判断留证据链。** 结果页分层展示分命题判断、年度指标、反向证据和关键不确定性。证据详情可查看原始字段、单位、计算过程、请求 ID 或年报原文页码。来源不一致时先比较口径与证据独立性。
- **支持继续研究。** 展示当前待补证据和未来需要跟踪的新信息，可保存任务、修改命题和年度范围后重新验证。
- **AI 与程序分工。** 可配置的 DeepSeek 或其他 OpenAI-compatible 模型通常调用两次，生成研究计划并综合证据与复核条件。Python 负责取数、计算、核对引用和限制结论；模型不可用或输出未通过校验时，页面如实标注本地规则或混合模式。

应用由 FastAPI 提供 HTTP 接口和原生 HTML/CSS/JS 静态页面，SQLite 保存研究。公开部署使用单个 Docker 服务，前端无需构建。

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

用 2025 财年对比 2024 财年，分别验证「盈利质量是否明显下降」和「是否意味着主营业务经营能力恶化」。本机验收与公开演示均显示，前者为部分支持，后者为证据不足。多个年度信号走弱，下降程度仍需判断依据，主营归因仍缺直接证据。实际页面以本次研究的证据和模型运行状态为准。

## 数据来源与环境差异

| 数据来源 | 用途 | 本机直连 | 公开实例 |
|---|---|---|---|
| 扶摇 REST | 按计划查询 A 股标的、年度财报和财务指标 | 可用，需配置授权密钥 | 使用服务端配置及授权范围内的数据 |
| [上交所披露的贵州茅台 2025 年报](https://big5.sse.com.cn/site/cht/www.sse.com.cn/disclosure/listedinfo/announcement/c/new/2026-04-17/600519_20260417_9QS4.pdf) | 对照财务数据与披露原因，保留原文页码 | 自动匹配已登记年报，也可上传官方 PDF | 自动匹配已登记年报，手动上传关闭 |
| iFinD MCP | 补充公告检索片段 | 已验收 `search_notice`，需显式启用 | 因试用数据授权范围限制关闭 |

`get_security_indicators` 与 `search_news` 为未做真实数据验收的入口。公告检索片段与官方原文分别标注。同一份年报的检索结果和原文件共用同一披露来源，不计为两份独立证据。

## 合规边界与已知限制

- 首版验证同一 A 股上市公司的可比较年度盈利质量与基本面。历史估值、同业比较、单季度口径和无法取得的证据会标为「无法验证」。
- 现金流走弱等信号可检验，主营业务利润归因需要分部收入、成本、费用至合并利润的量化桥接。公司披露的解释单独标注。
- 模型获得命题、研判所需的财务对照和原文片段。iFinD 检索片段不发往模型服务，试用数据和相关历史限本机直连。对外展示和再分发须遵循数据提供方授权。
- PDF 支持含文字层的年报及可校验的主要财务表格，尚无 OCR。上传原文件不进入数据库，重开保存记录后可重新上传补充材料。
- 研究结果仅用于证据核验。产品不提供买卖指令、确定性涨跌预测、收益承诺、账户或后台监控。

## 公开演示部署

公开演示部署在 Render Docker Web Service。免费实例可能休眠，首次访问可能需要等待冷启动。SQLite 位于非持久化文件系统，休眠、重启或重新部署后，访客研究历史可能清空。已从录屏复核公开端的研究主链路，录屏覆盖范围见 [测试报告](submission/TEST_REPORT.md)。 [Render Web 服务](https://render.com/docs/web-services) · [免费实例限制](https://render.com/docs/free)

1. 将审阅通过的源码提交到自己拥有的 GitHub 仓库。可以用私有仓库连接 Render。
2. 在 Render 连接仓库并创建 **Docker Web Service**，选一个实例。健康检查路径填 `/healthz`，使用 Dockerfile 的启动命令和平台注入的 `PORT`。 [Render Docker 说明](https://render.com/docs/docker)
3. 在服务端环境逐项设置 `THESISLENS_PUBLIC=1`、`IFIND_MCP_ENABLED=0`、具备评审展示授权的 `HITHINK_FINANCE_API_KEY`，以及 `LLM_API_KEY`、`LLM_BASE_URL`、`LLM_MODEL`。不要导入本机 `.env`，不要配置 iFinD 试用令牌。 [Render 环境变量与密钥](https://render.com/docs/configure-environment-variables)
4. 上线后检查 HTTPS 首页、静态资源和 `/healthz`。用两个浏览器会话完成一次研究与保存，确认彼此不可访问。再确认云端能访问扶摇、模型和官方年报，最后分享评审链接。

公开实例用 `Secure`、`HttpOnly`、`SameSite=Strict` 的浏览器 Cookie 隔离列表、详情和保存操作。更换浏览器或清除 Cookie 后无法找回原记录。公开模式只读取已登记的官方年报，手动 PDF 上传限本机且上限 20 MiB。昂贵接口共用每浏览器每 10 分钟 8 次、每实例滚动 24 小时 80 次及同时 2 项运行的限额。限额随进程重启重置，如需硬性的费用上限，请在数据和模型账户设置配额。

GitHub 收录源码和文档，演示 MP4 和交付 ZIP 随招聘测试材料单独提交。提交时排除 `.env`、`artifacts/`、SQLite、原始 PDF、日志、含敏感内容的截图及已下载的受限响应。提交材料和验证记录见 [AI 使用与验证记录](submission/AI_USAGE.md) 与 [测试报告](submission/TEST_REPORT.md)。
