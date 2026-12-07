
---

### 安装

1. 装好 [Python 3.11+](https://www.python.org/downloads/)（勾选 *Add python.exe to PATH*）和 [Docker Desktop](https://www.docker.com/products/docker-desktop/)。
2. 下载下面的 `cn-job-agent-<版本>.zip`，解压到纯英文路径（例如 `D:\cn-job-agent`）。
3. 双击 `install.bat`，装完会打开启动器；第一次打开网页时在「设置」页选模型、放经历、设求职画像。

升级：解压到新文件夹后运行 `.\install.bat -ImportFrom <旧文件夹>`。校验文件：`*.zip.sha256`（`Get-FileHash <zip> -Algorithm SHA256`）。

所有数据（经历库、求职画像、API key、数据库）只保存在你的电脑上。选云端模型时，JD、画像和检索到的经历片段会发给你选择的服务商。
