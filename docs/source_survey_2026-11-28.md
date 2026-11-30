# 岗位来源摸底（2026-11-28）

目的：弄清楚"持续搜索"到底能自动覆盖哪些公司，哪些只能靠高校就业网或手动转贴。
范围：`data/seed/campus_2027.yaml` 里的 125 家公司，加上目标城市（武汉、深圳、杭州、苏州）的部分高校就业网。

判定标准只有一条：**不登录、不过验证码、不破解签名或加密**，用公开页面本身调用的接口能不能拿到岗位列表。
碰到加密响应、WAF 挑战页、需要登录的，一律归到"不自动化"，不去绕。

方法：

1. 脚本抓每家招聘首页，按页面特征识别招聘系统（zhiye、飞书招聘、Moka、hotjob、Workday 等）。
2. 浏览器打开重点站点，看列表页实际调用的接口。
3. 用脚本直接调用这些接口，确认匿名可用、字段里有没有职责和要求。

数字是当天接口返回的在招总数，只说明量级，会随招聘季变化。

## 接入情况（2026-11-29）

A 类里除华为（参数还没调通）外的 31 个来源都已经接进 `collectors/`，并在真实网络上逐个跑过一次搜索和详情。高校就业网接了华科：服务端渲染，列表和公告正文公开。浙工大、武大、南科大的数据由页面脚本加载，接口还没摸清；B、C 类和其余来源没有接入。

接入时发现的细节：

- 京东的 `pageIndex` 从 0 开始；
- 快手的关键词字段是 `name`；
- OPPO 的接口不认关键词，每轮读一次全量再在本地按标题过滤；
- 亚马逊的 zstd 压缩响应在 httpx 里解码失败，改为只接受 gzip；
- 阿里要先查批次（`/searchCondition/listBatch`），岗位列表按批次搜索。阿里 2027 届应届生批次的招聘对象是 2026-11-01 至 2027-10-31 毕业，这条说明写进了 JD，交给届别规则判断。

## 国聘和 ncss 实测（2026-11-30）

央企、国企和没有独立招聘站的公司，校招大多发在这两个平台上。两个都在浏览器里看过列表页实际发的请求，再用脚本以项目自己的 User-Agent 直接调用，每次请求间隔 1 秒。

### 国聘（iguopin.com）：可以接，已接入

已接入为 `collectors/iguopin.py`（来源名 `iguopin`）：一次搜索带上画像里的全部目标城市，只搜校招，同一结果里重复的岗位和已过报名截止的岗位会跳过。真实网络上 "Python" 和 "数据分析" 各取 40 条，全部在目标城市、全部是校招、都有 JD。

- 接口在单独的子域：`POST https://gp-api.iguopin.com/api/jobs/v1/recom-job`。
  主站 `www.iguopin.com/api/...` 只是页面路由回退，所以从主站去试会以为接口不存在。
- 请求头：`Content-Type: application/json`、`Device: pc`、`Subsite: iguopin`。不需要登录、令牌或签名。
- 请求体：`{"search": {"page": 1, "page_size": 20, "keyword": "开发", "district": ["000000.420000.420100"], "nature": ["115xW5oQ"]}, "recom": {...}}`。
  - `district` 用"国家.省.市"编码：武汉 `000000.420000.420100`，深圳 `000000.440000.440300`，杭州 `000000.330000.330100`，苏州 `000000.320000.320500`。
  - `nature: ["115xW5oQ"]` 只看校招（`recruitment_type: ["1161T1j6"]` 效果相同）。
  - `page_size` 最大 20，传更大的值也只回 20 条。
- 列表每行直接带完整 JD（`contents`）、到区县的城市（`district_list[].area_cn`）、性质（校招、社招、兼职）、学历、专业、报名截止（`end_time`）和公司性质，不用再请求详情。
- 详情页链接：`https://www.iguopin.com/job/detail?id=<job_id>`，匿名可以打开。
- 实测数字：
  - "后端开发"全国 400 条；"开发"加城市条件后，武汉 236、深圳 218、杭州 157、苏州 92。
  - 每个城市取 20 条，全部在对应城市；武汉加校招条件后剩 193 条。
  - 全国 400 条像是单次搜索的上限，按城市分开搜时每个城市都能翻到最后一页（武汉第 12 页是最后 16 条）。
- `robots.txt` 是 `Disallow:` 为空，即不限制。
- 要注意：一个岗位可能挂多个城市（如"北京、上海、苏州、广州"），城市判断要看整个 `district_list`。

### ncss（国家大学生就业服务平台）：只能浅接，不建议作为主来源

- 列表：`GET https://www.ncss.cn/student/jobs/jobslist/ajax/?jobName=<关键词>&areaCode=<城市>&offset=<页>&limit=<条数>&...`，返回 JSON，匿名可用。
  之前以为要 CSRF 的 `/api/zeyuanhome/*` 不是岗位列表接口。
- 详情页：`/student/jobs/<jobId>/detail.html` 是服务端渲染，"职位详情"下面有完整的岗位职责、任职要求和具体地址。
- 限制：
  - **匿名只能翻到第 5 页**，第 6 页起返回"请登录后查看"。每次最多 20 条，所以每个"关键词 + 城市"组合最多拿到约 100 条。按规矩不登录，所以没有办法扫全量。
  - 列表里的城市只到省（`areaCodeName` 是"湖北""浙江"），要看详情页才知道具体城市。
  - 城市参数不稳定：武汉 `420100`、杭州 `330100` 有结果；深圳 `440300` 和广东 `440000` 搜"开发"都是 0 条，省级前缀 `44` 才有结果；苏州 `320500` 只有 1 条。
  - 关键词匹配也不稳定："后端"加武汉是 0 条，"开发"加武汉有结果。
  - 噪声大：平台总量 85 万多，夹杂大量兼职、实习、销售和服务岗。
- `robots.txt` 返回的是首页 HTML，没有实际规则。
- 结论：可以作为补充，用几个宽关键词，每个城市取前几页；不适合当作"扫全部岗位"的来源。

## 结论

| 类别 | 公司数 | 怎么接 |
|---|---|---|
| A. 已测通的公开接口 | 32 | 写采集器，每天跑 |
| B. 浏览器能看到接口，脚本还没测通 | 12 | 再花点时间确认请求格式 |
| C. 加密、WAF 或要登录 | 8 | 不自动化，手动转贴 |
| D. 没有独立招聘站，或种子里没有网址 | 其余 73 家分在这两类，名单见下 | 靠高校就业网、国聘或手动 |
| 未查看 | 同上 | 下一轮摸底 |

最划算的是两个招聘系统，一个采集器能覆盖一批公司：

- **zhiye（北森）**：14 家，校招约 900 条、社招约 4000 条，列表接口直接带职责和要求，不用再请求详情。vivo 用的是同一套系统，只是换了自己的域名（`hr-campus.vivo.com`），接口路径完全相同。
- **飞书招聘**：5 家，校招门户合计约 9000 条（含实习）。先 `POST /api/v1/csrf/token` 拿令牌，再调搜索接口，不需要页面签名参数 `_signature`。

## A. 已测通

### zhiye 平台（`https://<租户>.zhiye.com/api/Jobad/GetJobAdPageList`）

| 公司 | 租户 | 校招 | 社招 |
|---|---|---|---|
| 科大讯飞 | iflytek | 121 | 639 |
| 传音控股 | transsion | 160 | 726 |
| 中金公司 | cicc | 0 | 202 |
| 国信证券 | guosen | 59 | 51 |
| 宇树科技 | unitree | 36 | 39 |
| 石头科技 | roborock | 41 | 113 |
| 中科曙光 | sugon | 194 | 472 |
| 大华股份 | dahua | 127 | 184 |
| 欣旺达 | sunwoda | 0 | 119 |
| 纳思达 | ninestar | 19 | 8 |
| 京东方 | boe | 0 | 316 |
| 新华三 | h3c | 78 | 322 |
| 迈瑞医疗 | mindray | 65 | 135 |
| 中国人寿 | chinalife | 0 | 734 |
| vivo | 自有域名 hr-campus.vivo.com，需带 PortalId | 25 | — |

校招为 0 的几家，是这一季校招计划已经收起来了，或者校招挂在别的分类下，需要逐家看分类。

### 飞书招聘（`/api/v1/csrf/token` → `/api/v1/search/job/posts`，请求头 `website-path: campus`）

| 公司 | 站点 | 校招门户在招 |
|---|---|---|
| 字节跳动 | jobs.bytedance.com | 6536 |
| 小米 | xiaomi.jobs.f.mioffice.cn | 794 |
| 蔚来 | nio.jobs.feishu.cn | 973 |
| 小鹏 | xiaopeng.jobs.feishu.cn | 524 |
| 拓竹 | bambulab.jobs.feishu.cn | 166 |

列表里同时有校招和实习，需要按 recruit_type 或标题过滤。理想 `li.jobs.feishu.cn` 返回 404，得物站点看起来像飞书招聘，但接口返回错误码，两家都要再找正确入口。

### 自建站点

| 公司 | 接口 | 备注 |
|---|---|---|
| 腾讯 | join.qq.com | 已有采集器 |
| 阿里巴巴 | `POST campus-talent.alibaba.com/position/search?_csrf=` | 先 GET 页面拿 XSRF-TOKEN cookie；返回里有 graduationTime（毕业时间窗口），可直接判断届别 |
| 美团 | `POST zhaopin.meituan.com/api/official/job/getJobList` | 页面显示校招 552 个 |
| 京东 | `POST campus.jd.com/api/wx/position/page?type=present` | 132 |
| 快手 | `POST campus.kuaishou.cn/recruit/campus/e/api/v1/open/positions/simple` | 694 |
| 小红书 | `POST job.xiaohongshu.com/websiterecruit/position/pageQueryPosition` | 535，列表直接带 duty |
| 百度 | `POST talent.baidu.com/httservice/getPostListNew`（表单） | 162，列表带 serviceCondition（要求） |
| OPPO | `POST careers.oppo.com/openapi/position/pageNew` | 能返回，分页和分类参数待调 |
| 拼多多 | `POST careers.pddglobalhr.com/api/careers/api/recruit/position/list` | 列表带 jobDuty |
| 华为 | `GET career.huawei.com/reccampportal/services/portal/portalpub/getJob/newHr/page/...` | 必须带 Referer，否则 403；带上后返回 0 条，参数待调 |
| 亚马逊 | `GET amazon.jobs/en/search.json?country=CHN` | 中国 245 个，社招为主 |
| 英伟达 | Workday `POST /wday/cxs/nvidia/NVIDIAExternalCareerSite/jobs` | 搜 China 有 237 个，含 2027 New College Graduate |

## B. 能看到接口，脚本还没测通

| 公司 | 看到的情况 |
|---|---|
| 哔哩哔哩 | `/api/campus/position/positionList`，提示"ajSessionId不能为空"，需要先建会话 |
| 网易 | 只看到 `/api/campuspc/project/navigation/list`，列表接口没抓到 |
| 滴滴 | `recruit-portal-service`，只抓到 banner 接口 |
| 蚂蚁集团 | 页面跳回首页，没抓到列表接口 |
| 大疆 | 页面没有发出 api 请求，可能是服务端渲染 |
| 海康威视 | `/api/userfacade/...`，列表接口没抓到 |
| 招商银行 | 单页应用，没抓到接口 |
| 平安 | `/zztj-recruit-talent-webserver/rctt/...` |
| 工商银行 | 单页应用；脚本直连报 TLS 旧式重协商错误（农行、交行、吉利同样） |
| 建设银行 | `job2.ccb.com/tran/WCCMainPlatV5?TXCODE=...` |
| 中国移动 | hotjob 系统，页面在无头状态下没渲染出来 |
| 荣耀 | hotjob 系统，跳到 500 错误页 |

## C. 不自动化

| 公司 | 原因 |
|---|---|
| 中兴通讯、金山办公（WPS）、宁德时代 | Moka 系统，岗位接口返回加密数据 |
| 国家电网（含南瑞、国网信通） | 412，WAF 拦截 |
| 戴尔中国 | 403 |
| 国家开发银行（cdb2027.zhaopin.com） | 403 |

这几家改为：浏览时看到合适的，复制 JD，用 `cn-agent jd add` 交给本地模型判断。

## D. 没有独立招聘站，或种子里没有网址

- 只有公众号：唯品会、中国人保。
- 统一报名或考试：中国烟草（`bm.cpta.com.cn`）、各省烟草。
- 种子里没有网址：民生、光大、邮储、广发，以及中国电子、中国电科、航天科工、招商局、中石化、中石油、中车等央企。
- 按 `<公司>.zhiye.com` 猜测的租户不存在：TCL、BIGO、安克、浪潮、金蝶、用友、华泰证券、招商证券、中信证券、银联、微众银行、安谋科技、格力、中国太保。它们的招聘站需要人工找。

央企和银行的校招大多发在国聘（iguopin.com）、各自的公告页和高校就业网上，形式是"公告 + 岗位表"，不是结构化列表。

## 高校就业网

| 学校 | 站点 | 情况 |
|---|---|---|
| 华中科技大学 | job.hust.edu.cn | 服务端渲染列表 `searchJob.do?type=...`，公开 |
| 武汉大学 | xsjy.whu.edu.cn | 前端调 `/f/ajaxHome/ajax_cmsList...` 等 JSON，公开 |
| 南方科技大学 | career.sustech.edu.cn | 简章公开可读，正文由脚本加载，需要浏览器或找到它的数据接口 |
| 浙江工业大学 | zjut.jysd.com | 就业时代（jysd）平台，服务端渲染 `/campus/view/id/...` |
| 浙江大学、华中师大 | — | 单页应用，未细看 |
| 苏州大学、深圳大学、杭州电子科大 | — | 本次用的域名不对，需要找正确网址 |
| 国家大学生就业服务平台 | ncss.cn | 2026-11-30 已实测：列表公开但匿名只能翻 5 页，见上文"国聘和 ncss 实测" |

高校就业网的简章是自由文本：一篇公告里有多个岗位、专业、届别和截止日期。这部分适合交给本地模型抽字段，抽出来的每个字段都要附原文，由代码逐字核对。

## 未查看

Shopee、携程、联想、深信服、三七互娱、SHEIN、海尔、比亚迪、美的、南方电网、中国铁塔、中国电信、中国联通、进出口银行（国聘）、中国银行（chinahr）、中信银行、兴业银行；
外企：汇丰科技（SuccessFactors）、英特尔、施耐德（Taleo）、微软（Eightfold）、爱立信、西门子（Avature）、霍尼韦尔（Phenom）、SAP、苹果、AMD、高通。

## 和 11 月 27 日草稿的关系

工作区里有一份 11 月 27 日未提交的 `data/sources.yaml` 草稿，已经登记了 zhiye 的 11 家租户和 V2EX 酷工作。本次摸底补充了：

- zhiye 再加 3 家：京东方、新华三、迈瑞医疗（另有中国人寿，只有社招）；
- vivo 的校招在 `hr-campus.vivo.com`，不是 `vivo.zhiye.com`；
- 飞书招聘和 10 个自建站点的公开接口。

草稿里 C 类计划用登录后的浏览器低频跑 BOSS 等平台。这些平台的条款不允许自动抓取，建议这一类只保留手动转贴。
