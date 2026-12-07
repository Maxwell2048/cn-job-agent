<h1 align="center">国内求职 Agent</h1>

<p align="center">从企业官网找岗位，判断能不能投，再逐条对照你的经历找证据。</p>

![国内求职 Agent：概览、一次运行的执行路径、岗位的匹配结论](docs/images/hero.png)

<div align="center">

[**下载安装包**](https://github.com/Maxwell2048/cn-job-agent/releases/latest) · [在线演示](https://maxwell2048.github.io/cn-job-agent/) · [快速开始](#快速开始) · [功能](#功能) · [隐私](#隐私) · [常用命令](#常用命令) · [技术细节](#技术细节)

</div>

<div align="center">

[![Release](https://img.shields.io/github/v/release/Maxwell2048/cn-job-agent?label=release&color=black)](https://github.com/Maxwell2048/cn-job-agent/releases/latest)
[![CI](https://github.com/Maxwell2048/cn-job-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/Maxwell2048/cn-job-agent/actions/workflows/ci.yml)
[![Demo](https://github.com/Maxwell2048/cn-job-agent/actions/workflows/pages.yml/badge.svg)](https://maxwell2048.github.io/cn-job-agent/)
[![License: MIT](https://img.shields.io/badge/license-MIT-black.svg)](LICENSE)

</div>

## 介绍

国内求职 Agent 是一个在你自己电脑上运行的求职助手。它从 33 个企业招聘官网[采集岗位](#采集岗位)，用规则和第二个模型[判断你能不能投](#判断能不能投)，再把 JD 的每一条要求[对照你的经历找原文证据](#逐条找证据)。拿不准的[停下来等你决定](#停下来等你决定)；匹配好的岗位可以直接[生成简历、打招呼语和面试准备](#申请材料)。

每个结论都附原文：筛选结论附 JD 原句，每条证据是你经历库里的连续原文，程序逐字校验。模型可以提出疑问，但不能单方面淘汰一个岗位。

在线演示用一位虚构的候选人和企业官网的公开岗位，跑了一遍真实流水线，打开就能看到完整效果。有问题、建议或想加的招聘来源，欢迎提 [issue](https://github.com/Maxwell2048/cn-job-agent/issues)。

## 快速开始

### Windows 安装包（推荐）

1. 先装好 [Python 3.11+](https://www.python.org/downloads/)（安装时勾选 *Add python.exe to PATH*）和 [Docker Desktop](https://www.docker.com/products/docker-desktop/)。
2. 在 [Releases](https://github.com/Maxwell2048/cn-job-agent/releases/latest) 下载 `cn-job-agent-<版本>.zip`，解压到一个纯英文路径，例如 `D:\cn-job-agent`。
3. 双击 **`install.bat`**。安装程序分 6 步走完，每步都打勾或说明怎么修：

   | 步骤 | 做什么 |
   | --- | --- |
   | 1 检查环境 | Windows 版本、Python 版本、Docker、磁盘空间 |
   | 2 Python 环境 | 建 `.venv`，安装依赖（PyTorch CPU 版和向量模型运行库） |
   | 3 配置 | 生成 `.env`，数据库密码随机生成、只存在本机；建经历库文件夹 `experiences\` |
   | 4 数据库 | 拉起 Docker Desktop 和 PostgreSQL + pgvector 容器，升级库结构，导入校招资料 |
   | 5 向量模型 | 下载 E5 向量模型（约 470 MB，只需一次） |
   | 6 完成 | 自检后打开启动器 |

   可以重复运行：做过的步骤会跳过，不会覆盖 `.env` 和你的数据。日志在 `state\install.log`。
4. 安装完会打开**启动器**（以后双击 `launcher.bat` 或桌面快捷方式）。点 **启动并打开网页**，它依次检查 Docker、数据库、库结构，再在后台起网页服务。
5. 第一次打开网页会进入 **设置** 页，逐项打勾：
   - **语言模型**：自动探测本机正在运行的 OpenAI 兼容模型服务（llama.cpp、Ollama、LM Studio、vLLM 等），点选即可；也可以选云端服务商、填 API key。**测试连接** 会实测 JSON 输出和工具调用。
   - **经历库**：把项目和实习经历写成 `.md` 放进 `experiences\`（格式见里面的模板和 `demo\experiences\` 的虚构示例），点 **重新入库**。
   - **求职画像**：想找的岗位方向和关键词、目标城市、渠道、学历和工作年限。不预设任何行业。
6. 在网页上点 **开始采集**。采集完成后到 **岗位** 页，点一个岗位的 **运行 Agent**；停下来的岗位在 **岗位 › 等你确认** 里，点 **批准，继续匹配** 或 **不投**。

只想起服务、不要窗口时双击 `start.bat`。网络慢时可以先设置镜像：`$env:PIP_INDEX_URL="https://pypi.tuna.tsinghua.edu.cn/simple"`、`$env:HF_ENDPOINT="https://hf-mirror.com"`，再在同一个窗口运行 `.\install.bat`。

**升级**：把新版本解压到新文件夹，在新文件夹里运行 `.\install.bat -ImportFrom <旧文件夹>`，它会搬来 `.env`、`state\`、`experiences\`、`outputs\` 和画像文件。数据库容器按固定名字 `cn_job_agent` 复用，数据不动。

### 从源码运行（开发）

1. 准备 Python 3.11+、Node 22、Docker Desktop，以及 RAG 核心 [job-application-assistant](https://github.com/Maxwell2048/job-application-assistant)，在 `.env` 里用 `CN_JOB_RAG_HOME` 指向它。
2. 安装、建库、构建前端并启动：

   ```powershell
   py -3.12 -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -e ".[test]"
   copy .env.example .env        # 改掉数据库密码
   docker compose up -d db
   .\.venv\Scripts\cn-agent.exe setup        # 建表、导入校招数据、经历入库
   cd frontend; npm ci; npm run build; cd ..
   .\.venv\Scripts\cn-agent.exe serve        # http://127.0.0.1:8100
   ```

3. 打包安装包：`npm run build` 后运行 `python scripts/build_release.py --core <job-application-assistant 目录>`，产物在 `dist\`。推送 `v*` 标签时 GitHub Actions 会自动构建、在 Windows 上试装、再发布 Release。

## 功能

<table>
  <tr>
    <td width="50%"><img src="docs/images/postings.png" alt="岗位列表"><br><sub><b>岗位</b>：证据分、覆盖、状态，停下来的岗位直接写原因</sub></td>
    <td width="50%"><img src="docs/images/posting.png" alt="岗位详情"><br><sub><b>岗位详情</b>：一眼结论、覆盖图、按满足程度分组的逐条依据</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/run.png" alt="一次运行"><br><sub><b>一次运行</b>：LangGraph 实际走过的路径和每一步的耗时</sub></td>
    <td width="50%"><img src="docs/images/overview.png" alt="概览"><br><sub><b>概览</b>：用最近一次匹配回放系统做了什么</sub></td>
  </tr>
</table>

### 采集岗位

搜索规划 Agent 按你的岗位方向和目标城市，自己决定去哪些网站、搜什么关键词，读完标题再决定保存哪些，每次保存写一句理由。覆盖腾讯、字节、阿里、美团、快手、小红书、OPPO、蔚来、小鹏、讯飞、传音、大华、新华三、迈瑞等 33 个校招来源，外加国聘、字节、腾讯、小红书 4 个社招来源。重复的岗位不会再存；JD 改了会重新排队。

### 判断能不能投

工作年限、学历、院校层次、2027 届窗口、城市、外语、实习岗由规则逐句判断，每条结论附 JD 原句。经验要求在 2 年以内照常匹配，超过的直接筛掉并写明差几年。规则放行的岗位再交给第二个模型复核，多次投票，至少一半一致才算数。

### 逐条找证据

JD 被拆成逐条要求，每条在你的经历库里检索、由模型判断"直接支持 / 部分满足 / 缺少证据"，并引用原文。岗位页先给结论和覆盖图，再按"缺少证据 → 部分满足 → 已满足"排好，点开一条就能看到判断、依据、还缺什么。

### 停下来等你决定

需要人判断的岗位（比如你算不算 2027 届）停在检查点，进度存进数据库。批准就从断点继续，不投就结束，不用重跑，隔天在另一个进程里批准也可以。

### 申请材料

为匹配好的岗位生成定制中文简历（Word / Markdown）、150 字以内的 BOSS 直聘打招呼语，以及面试准备：自我介绍、项目深挖题、技术原理题、缺口题怎么诚实回答。每条内容都引用经历原文；工具名、数字和"多 Agent""生产环境"这类说法必须在原文里出现，否则删掉重写。

### 持续搜索

`cn-agent watch` 按间隔循环采集、匹配，写一份简报：新的高置信匹配，和需要你判断的岗位。推荐过的岗位两周没再出现会标"可能已下线"。

## 隐私

**你的经历、求职画像和匹配结果都存在你自己电脑上的 PostgreSQL 里。这个项目不收集、不上传任何数据，没有遥测。**

- **经历库**：只在本机读取和建索引，不复制进这个仓库。
- **采集**：只访问企业招聘官网公开的岗位接口，不登录、不过验证码，每个网站每秒最多 1 次请求。
- **语言模型**：选本机模型时数据不出电脑；选云端服务时，JD、画像和检索到的经历片段会发给你选择的服务商，`cn-agent llm check` 会写明发往哪里。不会自动从本机模型换成云端。LangSmith 追踪始终关闭。
- **申请材料**：姓名、电话、邮箱、教育背景从本机的简历底稿填入，不发给模型。
- **网页**：只监听 `127.0.0.1`；`.env`（含 API key）和求职画像不进 git。

## 常用命令

| 命令 | 做什么 |
| --- | --- |
| `cn-agent serve` | 打开网页界面 |
| `cn-agent collect` | 采集岗位（模型可用时用 Agent 模式，否则用规则模式） |
| `cn-agent run --pending --limit 20` | 筛选、复核、匹配还没运行的岗位 |
| `cn-agent run --resume <运行编号> --approve` | 批准一个停在检查点的岗位，从断点继续 |
| `cn-agent jd add --clipboard --city 杭州` | 粘贴一条在别处看到的 JD |
| `cn-agent materials <运行编号>` | 写定制简历和打招呼语 |
| `cn-agent interview <运行编号>` | 生成面试准备 |
| `cn-agent watch --interval 6` | 每 6 小时采集、匹配、写简报 |
| `cn-agent companies --city 武汉` | 看一个城市里 2027 届校招项目能不能投 |
| `cn-agent llm check --ping` | 当前模型、数据去向，实测 JSON 输出和工具调用 |
| `cn-agent eval score` | 用你标注的岗位计算推荐精确率和召回率 |

在 Windows 上命令是 `.\.venv\Scripts\cn-agent.exe`。

## 选择模型

所有模型都通过 OpenAI 兼容接口调用。最简单的是在网页 **设置** 页选：本机模型服务会被自动探测（先看 RAG 核心配置里的地址，再扫常用端口），选中后立即生效，不用重启。也可以在 `.env` 里写，或每次运行时用环境变量临时切换；优先级是：环境变量 > 设置页 > `.env`。复核模型可以单独设置（`CN_REVIEW_PROVIDER` / `CN_REVIEW_MODEL`），比如本机模型做提取和匹配、云端模型做复核。

| `CN_LLM_PROVIDER` | 服务 |
| --- | --- |
| `local` | 本机模型，数据不出本机 |
| `deepseek` · `qwen` · `zhipu` · `moonshot` · `doubao` · `siliconflow` | DeepSeek、通义千问、智谱 GLM、Kimi、豆包、硅基流动 |
| `openai` · `anthropic` · `gemini` · `openai_compatible` | OpenAI、Claude、Gemini 和其他兼容服务 |

## 范围与限制

- BOSS 直聘、猎聘、智联这类需要登录的平台不自动抓取；看到合适的岗位，把 JD 粘贴进来就能匹配。
- 校招届别窗口整理于 2026-11-21，大多来自高校就业网转载，投递前请以企业官网公告为准。
- 证据覆盖分只说明经历库里找到了多少证据，不是录用概率。
- 安装包面向 Windows 10/11；源码方式在其他系统上也能跑，但主要在 Windows 上开发和验证。

## 技术细节

<details>
<summary><b>技术栈</b></summary>

| 层 | 用了什么 |
| --- | --- |
| Agent 编排 | LangGraph：并行分支、`Send` 按要求扇出、`interrupt()` 人工检查点、`PostgresSaver` 检查点 |
| 工具调用 | LangChain `ChatOpenAI.bind_tools` + LangGraph `ToolNode`（搜索规划 Agent） |
| 检索 | E5 多语言向量存进 pgvector（HNSW），只重新编码内容变了的片段；`cn-agent parity` 验证和原 RAG 核心结果一致 |
| 后端 | FastAPI；运行和采集在后台线程池执行，节点更新通过 Server-Sent Events 推给浏览器 |
| 前端 | React 18 + TypeScript + Vite，没有 UI 组件库；颜色和动效规则见 [docs/ui-style.md](docs/ui-style.md) |
| 数据 | PostgreSQL 17 + pgvector，Alembic 迁移 |
| 质量 | 236 个 pytest 测试（含真实 PostgreSQL），GitHub Actions 每次推送运行，并自动重建演示站 |

</details>

<details>
<summary><b>工作原理</b></summary>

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

| 节点 | 做什么 |
| --- | --- |
| `rule_screen` | 不用模型，逐句检查工作年限（2 年以内放行）、博士学历、第一学历 985/211、QS 排名、年龄、实习岗、外语、城市和已知企业的届别窗口 |
| `extract` | 语言模型把 JD 拆成逐条要求，引用必须能在原文里逐字找到 |
| `decide` | 规则结论和模型提取的经验要求交叉核对：硬性不符筛掉，有疑问的交给你 |
| `cross_check` | 复核模型列出不满足的硬性条件，引用逐字核对，多次投票；规则已经判定的城市不再重复判断 |
| `human_review` | `interrupt()` 暂停，`cn-agent run --resume <编号> --approve` 继续 |
| `match_one` | 每条要求一个分支并行匹配，逐字引用校验；学历、专业、语言要求固定带上个人资料里的对应章节 |
| `summarize` / `finalize` | 按必需 / 优先加权算证据覆盖分，写报告和数据库 |

每次运行是一个 LangGraph 线程：暂停、失败或隔天批准，都从检查点继续，已完成的分支不重跑。

</details>

<details>
<summary><b>搜索规划 Agent 和采集来源</b></summary>

三个工具：`list_sources`（网站、届别判断、城市）、`search_jobs`（只返回标题和城市）、`save_jobs`（取完整 JD 入库，每次写一句理由）。

| 模式 | 说明 |
| --- | --- |
| Agent | 模型自己决定在哪个网站搜什么，读标题判断哪些符合画像再保存；必须先搜到才能保存 |
| 规则 | 每个届别窗口没排除的网站 × 每个岗位关键词；保留在目标城市、不是实习、不是招聘方测试岗位、不是画像里列为“不要的岗位类型”的结果；级别不看标题，由筛选按 JD 判断。社招来源只在画像接受社招时搜；经验要求同样交给筛选按 JD 判断 |
| auto | 模型可用且工具调用成功就用 Agent，否则改用规则，原因写进采集记录 |

33 个来源：腾讯；zhiye 平台 15 家（讯飞、传音、中金、国信、宇树、石头、曙光、大华、欣旺达、纳思达、京东方、新华三、迈瑞、中国人寿、vivo）；飞书招聘 5 家（字节、小米、蔚来、小鹏、拓竹）；阿里、美团、京东、快手、小红书、百度、拼多多、OPPO、亚马逊、英伟达；华中科技大学就业信息网；国聘。调研记录见 [docs/source_survey_2026-11-28.md](docs/source_survey_2026-11-28.md)。

4 个社招来源：国聘社招、字节跳动社招、腾讯社招、小红书社招。社招不看届别窗口，经验要求交给筛选规则判断。调研记录见 [docs/social_sources_2026-12-02.md](docs/social_sources_2026-12-02.md)。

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
- 截图来自演示站；`docs/images/make_hero.py` 把三张截图合成为开头的大图。
- CI 在 `pgvector/pgvector:pg17` 上跑 pyflakes 和全部测试，前端做类型检查和生产构建；推送到 main 后自动重新部署演示站。
- 发布：推送 `v*` 标签后，`release.yml` 构建前端、打包 RAG 核心（`vendor/job_rag`，MIT），在 Windows 上校验 SHA-256、运行安装程序并做冒烟测试，通过后用 `CHANGELOG.md` 的对应段落发布 Release。

</details>

## 路线图

- 更多社招来源（网易、快手、外企招聘系统、公共招聘网），以及一次粘贴多条 JD 的批量导入
- 按"搜索 → 入库 → 高分岗位"的转化率调整来源和关键词
- 用薪资、学历、技能、去重指纹给岗位排序

## 更新记录

见 [CHANGELOG.md](CHANGELOG.md) 和 [Releases](https://github.com/Maxwell2048/cn-job-agent/releases)。

## 许可

[MIT](LICENSE)
