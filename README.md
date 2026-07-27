# ArenaSchedule v3.0

一个使用真实 API 数据的电竞比赛查询与数据分析面板。

## 数据来源

- **OpenDota**：默认数据源，无需 API Key，提供最近的 Dota 2 职业赛果。
- **PandaScore**：可选数据源。配置 Token 后自动启用，覆盖 League of Legends、
  Valorant、CS2、Dota 2 等项目。

页面会显示数据源和抓取时间；接口失败时展示错误，不使用虚构比赛兜底。

## 本地运行

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

可选：复制 `.streamlit/secrets.toml.example` 为 `.streamlit/secrets.toml`，
并填入 PandaScore Token：

```toml
PANDASCORE_TOKEN = "your-token"
```

也可使用环境变量 `PANDASCORE_TOKEN`。

## 功能

- 战队、游戏、赛事筛选
- 比赛状态、时间、比分与来源详情
- 基于当前真实数据生成的统计摘要与日报
- 赛事活跃度图表
- 明细 CSV 导出
- 五分钟缓存与手动刷新
- API 超时、异常与空结果处理

## 测试

```bash
pytest -q
```
