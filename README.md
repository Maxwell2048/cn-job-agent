# 国内求职 Agent

**从企业官网找岗位，读懂每一条 JD，再到你的经历里逐条找证据。** 它告诉你哪些岗位值得投、哪些硬性条件你不满足、简历该写什么，每个结论都能点开核对原文。

[![CI](https://github.com/Maxwell2048/cn-job-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Maxwell2048/cn-job-agent/actions/workflows/ci.yml)
[![Demo](https://github.com/Maxwell2048/cn-job-agent/actions/workflows/pages.yml/badge.svg)](https://maxwell2048.github.io/cn-job-agent/)

[**在线演示**](https://maxwell2048.github.io/cn-job-agent/) · [快速开始](#快速开始) · [工作原理](#工作原理) · [技术细节](#技术细节)

![概览：用一次真实匹配回放系统做了什么](docs/images/overview.png)

<sub>截图来自公开演示版：候选人是虚构的，岗位来自企业官网的公开招聘信息，结果由真实流水线预先生成。</sub>

## 为什么做它

应届和初级岗位的求职，时间大多浪费在三件事上：

- **岗位散在几十个企业官网上**，每个网站都要单独搜，同一个岗位反复看到。
- **能不能投要读完全文才知道**："2027 届""3 年以上经验""第一学历 985"这类门槛藏在 JD 中间，投完才发现不符合。
- **简历和 JD 对不上**，用通用 AI 改简历又容易编出自己没做过的事。

国内求职 Agent 把这三件事交给一组协作的 Agent：一个去找岗位，一个判断能不能投，一个逐条找证据，一个写申请材料。拿不准的地方停下来问你。

## 它能为你做什么

### 1. 自动找岗位

从 33 个企业招聘官网和校招平台采集岗位：腾讯、字节、阿里、美团、快手、小红书、OPPO、蔚来、小鹏，以及讯飞、传音、大华、新华三、迈瑞等。搜索规划 Agent 按你的岗位方向和目标城市自己决定去哪搜、搜什么，重复的岗位不会再存一次。

![岗位列表：分数、覆盖、状态，停下来的岗位直接写原因](docs/images/postings.png)

### 2. 先告诉你能不能投

工作年限、学历、院校层次、届别窗口、城市、外语、实习岗这些硬性条件由规则逐句判断，每条结论都附 JD 原句。规则放行的岗位再交给第二个模型复核一遍。经验要求在 2 年以内的照常匹配；超过的直接筛掉，并写明差几年。

### 3. 一眼看清匹配程度

每个岗位先给结论：证据覆盖分、你的优势、要补的地方、需要你确认的一个问题，再用一张覆盖图按学历、技能、经验分类展示。往下是逐条要求，按"缺少证据 → 部分满足 → 已满足"排好，点开就能看到判断理由、经历原文、还缺什么。

![岗位详情：结论、覆盖图、按满足程度分组的逐条依据](docs/images/posting.png)

### 4. 拿不准的，停下来问你

需要人判断的岗位（比如你算不算 2027 届）会停在检查点，进度存进数据库。你在网页上点"批准"就从断点继续匹配，点"不投"就结束，不用重跑。

### 5. 写有依据的申请材料

对匹配好的岗位，生成定制的中文简历（Word / Markdown）、150 字以内的 BOSS 直聘打招呼语，以及面试准备：自我介绍、项目深挖题、技术原理题、缺口题怎么诚实回答。每条内容都引用经历原文，程序逐条核对，不允许编造工具、数字或经历。

### 6. 持续搜索

`cn-agent watch` 按间隔循环：采集新岗位 → 筛选匹配 → 写一份简报，列出新的高置信匹配和需要你判断的岗位。岗位 JD 改了会重新排队，推荐过的岗位两周没再出现会标"可能已下线"。

## 为什么结果可信

| 原则 | 做法 |
| --- | --- |
| 每个结论都有原文 | 筛选结论附 JD 原句；每条证据必须是经历库里某一节的连续原文，程序逐字校验，对不上的丢弃 |
| 模型不能单方面淘汰岗位 | 硬性条件由规则判断；模型提取或复核发现的问题只会让岗位停下来等你，从不直接筛掉 |
| 多次复核，少数服从多数 | 复核模型用不同措辞跑多次，至少一半一致才算数；可以用另一个更大的模型做复核 |
| 不编造经历 | 申请材料里的工具名、数字和"多 Agent""生产环境"这类说法，必须在引用的原文里出现 |
| 可以量化准确率 | 自带评测：标注岗位合不合适，计算推荐的精确率、召回率和转人工比例；换模型或改提示词后可以对比 |
| 数据留在本机 | 经历库、向量和结果存在本机 PostgreSQL；可以只用本机模型，数据不出电脑 |

## 工作原理

```mermaid
flowchart LR
    A[搜索规划 Agent<br/>选来源、搜关键词、存岗位] --> B[筛选 Agent<br/>规则判断硬性条件]
    A --> X[提取 Agent<br/>把 JD 拆成逐条要求]
    B --> D{汇总决策}
    X --> D
    D -- 硬性不符 --> R[报告]
    D -- 通过 --> C{复核 Agent<br/>第二个模型多次投票}
    D -- 需要确认 --> H[停在检查点<br/>等你决定]
    C -- 有疑问 --> H
    H -- 批准 --> M
    C -- 通过 --> M[匹配 Agent<br/>每条要求并行找证据]
    M --> S[证据覆盖评分] --> R
    R --> W[材料 Agent / 面试准备]
```

每次运行是一个 LangGraph 线程，检查点存在 PostgreSQL：暂停、失败或第二天在另一个进程里批准，都能从断点继续。网页上能看到实际走过的路径和每一步的耗时，运行中实时更新。

![一次运行：执行路径、结果和每一步](docs/images/run.png)

## 快速开始

需要 Python 3.11+、Docker Desktop，以及 RAG 核心 [job-application-assistant](https://github.com/Maxwell2048/job-application-assistant)（经历库和 E5 向量模型）。以下命令在 Windows PowerShell 中运行。

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[test]"
Copy-Item .env.example .env                       # 改掉数据库密码，选择语言模型
Copy-Item profile.example.yaml profile.local.yaml # 填岗位方向、城市和学位证月份
docker compose up -d db
.\.venv\Scripts\cn-agent.exe setup                # 建表 + 导入校招数据 + 画像 + 经历入库
cd frontend; npm ci; npm run build; cd ..
.\.venv\Scripts\cn-agent.exe serve                # 打开 http://127.0.0.1:8100
```

在网页上点"开始采集"，或者用命令行：

```powershell
.\.venv\Scripts\cn-agent.exe collect                     # 采集岗位
.\.venv\Scripts\cn-agent.exe run --pending --limit 20    # 筛选、复核、匹配新岗位
.\.venv\Scripts\cn-agent.exe jd add --clipboard --city 杭州   # 粘贴一条在别处看到的 JD
.\.venv\Scripts\cn-agent.exe materials <运行编号>         # 写简历和打招呼语
.\.venv\Scripts\cn-agent.exe watch --interval 6          # 每 6 小时自动跑一轮
```

## 选择模型

所有模型都通过 OpenAI 兼容接口调用，在 `.env` 里选，也可以每次运行时用环境变量切换：

| `CN_LLM_PROVIDER` | 服务 |
| --- | --- |
| `local` | 本机模型，数据不出本机 |
| `deepseek` · `qwen` · `zhipu` · `moonshot` · `doubao` · `siliconflow` | DeepSeek、通义千问、智谱 GLM、Kimi、豆包、硅基流动 |
| `openai` · `anthropic` · `gemini` · `openai_compatible` | OpenAI、Claude、Gemini 和其他兼容服务 |

复核模型可以单独设置（`CN_REVIEW_PROVIDER` / `CN_REVIEW_MODEL`）：比如本机模型做提取和匹配，云端模型做复核。`cn-agent llm check --ping` 会写明数据发往哪里，并实测 JSON 输出和工具调用。

## 数据与隐私

- `.env`（含 API key）和求职画像不进 git；经历原文留在 RAG 核心的仓库里，这个仓库不复制。
- 用云端模型时，JD、画像和检索到的经历片段会发送给你选择的服务商；本机模型不会自动换成云端。LangSmith 追踪始终关闭。
- 网页服务只监听本机地址。

## 范围与限制

- 只读取企业招聘官网公开的岗位接口：不登录、不过验证码、每个网站每秒最多 1 次请求。BOSS 直聘、猎聘、智联这类需要登录的平台不自动抓取；看到合适的岗位，可以把 JD 粘贴进来匹配。
- 校招届别窗口整理于 2026-11-21，大多来自高校就业网转载，投递前请以企业官网公告为准。
- 证据覆盖分只说明经历库里找到了多少证据，不是录用概率。
- 主要在 Windows 上开发和验证。

## 路线图

已完成：采集与搜索规划 Agent、筛选 / 复核 / 匹配流水线、人工检查点、网页界面（实时执行轨迹、浅色和深色）、简历与打招呼语、面试准备、持续搜索与简报、评测集、CI 和公开演示。

接下来：

- 更多社招来源（企业官网社招栏目、国聘、公共招聘网），以及一次粘贴多条 JD 的批量导入
- 按"搜索 → 入库 → 高分岗位"的转化率调整来源和关键词
- 用 enrich / rank 字段（薪资、学历、技能、去重指纹）给岗位排序

## 技术细节

<details>
<summary><b>技术栈</b></summary>

| 层 | 用了什么 |
| --- | --- |
| Agent 编排 | LangGraph：并行分支、`Send` 按要求扇出、`interrupt()` 人工检查点、`PostgresSaver` 检查点 |
| 工具调用 | LangChain `ChatOpenAI.bind_tools` + LangGraph `ToolNode`（搜索规划 Agent） |
| 检索 | E5 多语言向量存进 pgvector（HNSW），只重新编码内容变了的片段；`cn-agent parity` 验证和原 RAG 核心结果一致 |
| 后端 | FastAPI；运行和采集在后台线程池执行，节点更新通过 Server-Sent Events 推给浏览器 |
| 前端 | React 18 + TypeScript + Vite，没有 UI 组件库；CSS 变量定义颜色和动效，规则见 [docs/ui-style.md](docs/ui-style.md) |
| 数据 | PostgreSQL 17 + pgvector，Alembic 迁移 |
| 质量 | 236 个 pytest 测试（含真实 PostgreSQL），GitHub Actions 每次推送运行，并自动重建演示站 |

</details>

<details>
<summary><b>Agent 图的节点</b></summary>

| 节点 | 做什么 |
| --- | --- |
| `rule_screen` | 不用模型，逐句检查工作年限（2 年以内放行）、博士学历、第一学历 985/211、QS 排名、年龄、实习岗、外语、城市，以及已知企业的校招届别窗口 |
| `extract` | 语言模型把 JD 拆成逐条要求，引用必须能在原文里逐字找到 |
| `decide` | 规则结论和模型提取的经验要求交叉核对：硬性不符筛掉，有疑问的交给你 |
| `cross_check` | 复核模型列出求职者不满足的硬性条件，引用逐字核对，多次投票；规则已经判定的城市不再重复判断 |
| `human_review` | `interrupt()` 暂停，`cn-agent run --resume <编号> --approve` 继续 |
| `match_one` | 每条要求一个分支并行匹配：direct / related / insufficient，逐字引用校验；学历、专业、语言要求固定带上个人资料里的对应章节 |
| `summarize` / `finalize` | 按必需 / 优先加权算证据覆盖分，写报告和数据库 |

</details>

<details>
<summary><b>搜索规划 Agent 和采集来源</b></summary>

三个工具：`list_sources`（网站、届别判断、城市）、`search_jobs`（只返回标题和城市）、`save_jobs`（取完整 JD 入库，每次写一句理由）。

| 模式 | 说明 |
| --- | --- |
| Agent | 模型自己决定在哪个网站搜什么，读标题判断哪些符合画像再保存；必须先搜到才能保存 |
| 规则 | 每个届别窗口没排除的网站 × 每个岗位关键词；保留在目标城市、不是实习和中高级岗的结果 |
| auto | 模型可用且工具调用成功就用 Agent，否则改用规则，原因写进采集记录 |

33 个来源：腾讯；zhiye 平台 15 家（讯飞、传音、中金、国信、宇树、石头、曙光、大华、欣旺达、纳思达、京东方、新华三、迈瑞、中国人寿、vivo）；飞书招聘 5 家（字节、小米、蔚来、小鹏、拓竹）；阿里、美团、京东、快手、小红书、百度、拼多多、OPPO、亚马逊、英伟达；华中科技大学就业信息网；国聘。各站点的调研记录见 [docs/source_survey_2026-11-28.md](docs/source_survey_2026-11-28.md)。

</details>

<details>
<summary><b>准确率、增量和评测</b></summary>

```powershell
.\.venv\Scripts\cn-agent.exe eval export --limit 100   # 导出岗位，标注 fit / no_fit
.\.venv\Scripts\cn-agent.exe eval score                # 推荐精确率、召回率、转人工比例
.\.venv\Scripts\cn-agent.exe eval rescreen             # 用当前模型重跑筛选和复核，不改动记录
.\.venv\Scripts\cn-agent.exe digest --hours 24         # 只看简报
```

每次采集给再次出现的岗位记 `last_seen_at`；JD 内容变了就更新原文并重新排队。简报写在 `outputs/digest/`，标注文件在 `state/eval/`，都不进 git。

</details>

<details>
<summary><b>申请材料的校验规则</b></summary>

| 规则 | 怎么保证 |
| --- | --- |
| 只用经历库原文 | 每条要点、简介和打招呼语都要列出依据的章节编号；项目要点只能引用本项目的章节 |
| 不新增事实 | 英文工具名和每个数字必须出现在引用原文里；"多 Agent""工具调用""生产环境"这类说法也必须原文里有 |
| 表述边界 | 拦截夸大说法、内部核对用语和团队人数 |
| 不通过就重写 | 校验结果交回模型重写；仍不通过的单条内容删除并在页面上列出 |
| 个人信息不出本机 | 姓名、电话、邮箱、教育背景从本机简历底稿填入，不发给模型 |

</details>

<details>
<summary><b>表结构</b></summary>

```mermaid
erDiagram
    companies ||--o{ campus_programs : has
    companies |o--o{ job_postings : "linked to"
    job_postings ||--o{ agent_runs : "run on"
    agent_runs ||--o{ requirement_matches : judges
    job_postings {
        text jd_text
        string channel "campus / social / unknown"
        string status "new / review / screened_out / matched / failed"
    }
    agent_runs {
        string id "= LangGraph thread_id"
        string status "running / interrupted / rejected / done / failed"
        json screening
        json summary
        json trace
    }
    requirement_matches {
        string verdict "direct / related / insufficient"
        json evidence "逐字引用 + 来源行号"
    }
    campus_programs {
        date window_start
        date window_end
        string basis "testamur / cscse_cert / graduation_cert"
    }
    kb_chunks {
        string chunk_id "内容哈希"
        vector embedding "384 维，HNSW cosine"
    }
```

</details>

<details>
<summary><b>公开演示和持续集成</b></summary>

- 演示站用只读模式构建（`VITE_STATIC_DEMO=1`），读取 `demo/snapshot/` 里的 API 快照，不需要服务器。
- `demo/` 里是一位虚构候选人。`demo/build_demo.py` 在独立的演示数据库里跑一遍真实流水线，`demo/export_snapshot.py` 导出静态 JSON。
- CI 在 `pgvector/pgvector:pg17` 上跑 pyflakes 和全部测试，前端做类型检查和生产构建；推送到 main 后自动重新部署演示站。

</details>
