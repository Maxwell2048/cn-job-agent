# 更新记录

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [1.1.0] - 2026-12-07

真正的 Windows 安装程序：下载一个 `setup.exe`，按向导安装，从开始菜单打开，像普通软件一样使用。

### 新增

- **安装程序 `cn-job-agent-1.1.0-setup.exe`**（Inno Setup）：中文向导，装在当前用户目录、不需要管理员权限；开始菜单和桌面快捷方式、经历库文件夹入口；在「设置 › 应用」里可以卸载。安装时初始化内置数据库。升级直接运行新版安装程序，数据保留；卸载时询问是否删除数据，默认保留。
- **全部内置**：Python 3.12 和全部依赖、PostgreSQL 16 + pgvector（conda-forge）、E5 向量模型、网页界面。不再需要 Python、Docker、命令行或联网下载。内置数据库只监听 127.0.0.1，端口自动避开已占用的。
- **桌面程序 `CNJobAgent.exe`**：先显示启动画面，再启动数据库和服务，在独立的程序窗口里打开界面（Edge 应用模式，没有地址栏和标签页）；关掉窗口即退出，数据库一起停下。重复打开只会再开一个窗口；出错时弹窗说明并给出日志位置（`state\app.log`）。
- `cn-agent bundle init|start|stop|status`：安装版内置数据库的初始化、启动和停止。
- 发布流水线改为：在 Windows 上组装运行环境、编译程序、建库起服务做冒烟测试、打包；再在干净的 Windows 上静默安装、检查、卸载（确认数据保留），全部通过后才发布。

### 移除

- 1.0.0 的 zip 包、`install.bat`、`launcher.bat`、`start.bat` 和 PowerShell 启动器。它们依赖本机的 Python、Docker 和命令行环境，在不同电脑上不可靠。源码方式仍然可以用 Docker 运行数据库。

## [1.0.0] - 2026-12-07

第一个安装包版本：下载、双击安装、在网页上点选完成设置，不用手改配置文件。

### 新增

- **Windows 安装包**：`cn-job-agent-1.0.0.zip` 自带构建好的网页和 RAG 核心（`vendor/job_rag`，来自 job-application-assistant，MIT），附 SHA-256 校验文件。
- **安装程序 `install.bat`**：6 步完成环境检查（Windows、Python 3.11+、Docker、磁盘）、虚拟环境和依赖、`.env`（随机数据库密码）、经历库文件夹、数据库容器和库结构、校招资料、向量模型下载。每一步失败都给出修复办法；可重复运行，不覆盖已有配置；日志写入 `state\install.log`。支持 `-ImportFrom` 从旧版本文件夹搬配置和数据。
- **启动器 `launcher.bat`**：图形窗口显示网页服务、Docker、数据库和当前模型的状态，一键启动或停止，内置环境自检，第一次运行时在桌面建快捷方式。还有设置没完成时直接打开「设置」页。`start.bat` 是无窗口版本，已在运行时只打开浏览器。
- **网页「设置」页**：逐项检查数据库、检索核心、向量模型、经历库、语言模型、校招资料和求职画像，没完成的项旁边有对应按钮（升级库结构、导入资料、重新入库、选模型、设画像）。概览页在有未完成项时提示。
- **本机模型自动探测**：依次询问 RAG 核心配置里的地址和常用本机端口（llama.cpp、Ollama、LM Studio、vLLM、SGLang 等）的 `/v1/models`，列出已加载的模型。选中后写入 `state/local_model.json` 并立即生效，不用重启。没有任何本机配置时自动用第一个已加载的模型。
- **在网页上切换模型**：本机模型或云端服务商（DeepSeek、通义千问、智谱、Kimi、豆包、硅基流动、OpenAI、Claude、Gemini、其他 OpenAI 兼容服务）；API key 只存本机，接口从不回传。**测试连接** 实测 JSON 输出和工具调用。优先级：环境变量 > 设置页 > `.env`。
- `cn-agent embedder`：把向量模型下载到本机缓存，之后可以离线运行。
- **发布流水线** `release.yml`：推送 `v*` 标签后构建网页、打包，在 Windows 上校验、安装并做冒烟测试，通过后发布 Release；标签和 `pyproject.toml` 版本不一致或缺少更新记录时拒绝发布。

### 变更

- 数据库容器使用固定的 Compose 项目名 `cn_job_agent`，新版本解压到别的文件夹也沿用同一个数据卷。
- `.bat` 和 `.ps1` 在任何检出里都保持 CRLF 换行（`.gitattributes`），Linux 上打的包也能在 cmd 里正常运行。
- 网页 API 的版本号取自安装的包版本。

### 此前已有的功能

- 从 33 个企业招聘官网采集校招和社招岗位，搜索规划 Agent 按画像选来源和关键词。
- 规则筛选加第二个模型复核，筛选结论附 JD 原句；模型不能单方面淘汰岗位。
- 对 JD 的每条要求在经历库里检索原文证据，程序逐字校验；拿不准的停在检查点等人决定。
- 根据匹配结果生成中文简历、打招呼语和面试准备；定时采集和简报；React 网页界面和在线演示。

[1.1.0]: https://github.com/Maxwell2048/cn-job-agent/releases/tag/v1.1.0
[1.0.0]: https://github.com/Maxwell2048/cn-job-agent/releases/tag/v1.0.0
