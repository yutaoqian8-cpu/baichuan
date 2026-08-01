# ArenaSchedule v5

一个查询 **CS2、Valorant 和英雄联盟**真实职业赛事的 Streamlit 智能助手。

## 核心能力

- 从 PandaScore 查询真实的进行中、未开始和已结束赛事
- 可解释的中文自然语言查询：`BLG 下一场比赛`、`本周 Valorant 赛程`、`8月3日 LPL 比赛`
- 多轮追问：先查询 BLG，再输入 `只看赢了的`、`换成 TES` 或 `清空条件`
- 根据实时数据动态建立战队与联赛索引，支持简称、标点差异和轻微拼写错误
- 遇到无效日期、冲突状态或重名实体时主动澄清，不直接返回模糊答案
- 给出下一场比赛、直播数量和近期胜负等有数据依据的简短洞察
- 综合直播状态、关注战队和赛事重要程度排序
- 收藏战队、查询历史、CSV 导出和带提前 15 分钟提醒的 iCalendar 导出
- 请求自动重试；接口失败时使用不含 Token 的本地赛事缓存降级，并明确显示数据新鲜度
- 会话指标只保存在当前 Streamlit 会话，不上传查询内容或凭据

默认只收录主流赛事：

- 英雄联盟：LPL、LCK、LEC、LCS、MSI、全球总决赛、First Stand
- Valorant：VCT 各赛区、Kickoff、Masters、Champions
- CS2：Major、IEM、ESL、BLAST、PGL、StarLadder、EWC 等

## 获取数据 Token

前往 <https://www.pandascore.co/> 注册并复制 API Token。Token 只用于 API 请求，不会写入本地缓存。

## 本地运行

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
Copy-Item .streamlit\secrets.toml.example .streamlit\secrets.toml
python -m streamlit run app.py
```

然后在 `.streamlit/secrets.toml` 中填入真实 Token。

## 代码结构

```text
core/agent.py          多轮对话、澄清和回答生成
core/entities.py       动态战队与联赛识别
core/pandascore.py     API 请求、重试与数据规范化
core/storage.py        不含凭据的本地降级缓存
features/query_agent.py  中文意图解析、过滤与相关性排序
features/calendar_export.py  日历提醒导出
app.py                 Streamlit 页面和会话交互
```

## 测试与质量检查

```powershell
pip install -r requirements-dev.txt
ruff format --check .
ruff check .
mypy
pytest -q
```

GitHub Actions 会在推送和 Pull Request 时自动执行以上检查。

## 部署到 Streamlit Cloud

选择仓库的 `main` 分支和 `app.py`，然后在应用的 **Settings → Secrets** 中填写：

```toml
PANDASCORE_TOKEN = "你的Token"
```

请勿提交真实 `.streamlit/secrets.toml`；该文件已被 `.gitignore` 排除。
