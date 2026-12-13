# ArenaSchedule v6.0

ArenaSchedule 使用 Streamlit 展示 **CS2、Valorant 和英雄联盟**职业赛事。v6.0 延续 v5.1 的北京时间赛历和多轮查询，部署入口仍为 `app.py`，支持 Python 3.11 及以上版本。

## 核心能力

- 从 PandaScore 分页获取比赛，未开始赛事前瞻 30 天，已结束赛事回看 30 天
- 首页按北京时间分日浏览，可切换今天、未来 7 天、近 7 天赛果或全部已加载赛事
- 展示赛季、阶段、BO 赛制、比分、改期标记和可用转播链接
- 可解释的中文自然语言查询：`BLG 下一场比赛`、`本周 Valorant 赛程`、`8月3日 LPL 比赛`
- 多轮追问：先查询 BLG，再输入 `只看赢了的`、`换成 TES` 或 `清空条件`
- 根据实时数据动态建立战队与联赛索引，支持简称、标点差异和轻微拼写错误
- 遇到无效日期、冲突状态或重名实体时主动澄清，不直接返回模糊答案
- 给出下一场比赛、直播数量和近期胜负等有数据依据的简短洞察
- “下一场”按开赛时间正序，“最近 N 场”按开赛时间倒序
- 收藏战队、查询历史、CSV 导出和带提前 15 分钟提醒的 iCalendar 导出
- 请求自动重试；接口失败时使用不含 Token 的本地赛事缓存降级，并明确显示数据新鲜度
- 会话指标只保存在当前 Streamlit 会话，不上传查询内容或凭据

首页默认显示重点赛事。切换到「全部已收录」可查询 PandaScore 在当前窗口内提供的其他赛区、次级联赛和预选赛。重点赛事包括：

- 英雄联盟：LPL、LCK、LEC、LCS、LCP、MSI、全球总决赛、First Stand
- Valorant：VCT 各赛区、Kickoff、Masters、Champions
- CS2：Major、IEM、ESL、BLAST、PGL、StarLadder、EWC 等

每个游戏和状态最多加载 10 页。接口出错或仍有未加载页面时，页面会提示数据缺口。赛程按数据源公布时间展示。

## 获取数据 Token

前往 <https://www.pandascore.co/> 注册并复制 API Token。Token 只用于 API 请求，不会写入本地缓存。

## 本地运行

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
New-Item -ItemType Directory -Force .streamlit
Copy-Item secrets.toml.example .streamlit\secrets.toml
```

在 `.streamlit/secrets.toml` 中填入真实 Token，或设置环境变量 `PANDASCORE_TOKEN`，然后运行 `python -m streamlit run app.py`。

## 从 v5.1 升级

- 保留原来的启动命令、密钥名和部署方式。服务端继续读取 `.cache/matches.json` 的 v1 格式。
- 使用服务器配置的 Token 时，完整快照写入本地文件。访客手动输入的 Token 只使用当前会话的内存缓存，切换 Token 后清除上一份个人数据。重启会话后需重新获取。
- 分页失败、达到页数上限或记录格式异常时，展示可用比赛和缺口提示，保留上次完整快照。遇到网络故障或限流时，显示带原时间戳的缓存。鉴权失败会明确报错。磁盘写入失败时，仍可查看本次结果。
- 同步结果复用 5 分钟，点击刷新可提前重新获取。筛选变化会重新计算当前追问，查询次数只统计主动提交。

## 各模块的职责

| 模块 | 职责 |
| --- | --- |
| `app.py` | 读取配置，选择数据源和缓存，启动 Streamlit |
| `ui/page.py`、`ui/cards.py` | 页面交互、分页、赛事卡片、查询反馈与导出按钮 |
| `core/domain.py`、`core/competitions.py` | 比赛模型、时区、时间窗口和重点赛事规则 |
| `core/sync.py` | 定义数据源与快照接口，处理数据缺口和故障回退 |
| `core/pandascore.py`、`core/storage.py` | 实现 PandaScore 请求、数据转换、文件与会话缓存 |
| `core/schedule.py` | 赛历视图、筛选、上下文重放、历史与指标 |
| `core/agent.py`、`core/entities.py`、`features/query_agent.py` | 理解中文查询、识别实体、澄清歧义和生成回答 |
| `features/analytics.py`、`features/calendar_export.py`、`features/daily_report.py` | 表格、日历提醒与简报 |

新增数据源时，实现 `MatchSource.fetch(*, now)`，将赛事规范为带时区的 `Match`，返回 `Feed`。部分数据缺失时填写 `warnings`，整体失败时抛出 `DataSourceError`。在 `app.py` 中接入数据源、支持的游戏和凭据配置。可用 `tests/test_sync.py` 的 `FixtureSource` 验证接口。

## 测试与质量检查

```powershell
pip install -r requirements-dev.txt
ruff format --check .
ruff check .
mypy
pytest -q
```

## 部署到 Streamlit Cloud

选择仓库的 `main` 分支和 `app.py`，然后在应用的 **Settings → Secrets** 中填写：

```toml
PANDASCORE_TOKEN = "你的Token"
```

请勿提交真实 `.streamlit/secrets.toml`；该文件已被 `.gitignore` 排除。
