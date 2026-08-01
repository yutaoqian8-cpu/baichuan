# ArenaSchedule v4

一个查询 **CS2、Valorant 和英雄联盟**真实职业赛事的 Streamlit 智能助手。

## 能做什么

- 从 PandaScore 查询真实的进行中、未开始和已结束赛事
- 支持可解释的中文自然语言查询，例如：
  - `明天有哪些 Valorant 比赛`
  - `查 BLG 最近的比赛`
  - `今天 CS2 直播`
  - `BLG 下一场比赛`
  - `8月3日 LPL 赛程`
- 支持“最近五场 / 下一场 / 未来 N 天”等数量与时间表达；无结果时会判断是关键词、日期、状态还是游戏范围过窄，并给出调整建议
- 展示北京时间、联赛、对阵、比分、BO 赛制和直播链接
- 五分钟缓存、手动刷新、CSV 导出
- 自动翻页抓取每个游戏/状态最多 300 场，并识别 BLG、LPL、LCK、LEC、LCS 等常用缩写
- 默认只收录主流赛事：
  - 英雄联盟：LPL、LCK、LEC、LCS、MSI、全球总决赛、First Stand
  - Valorant：VCT 各赛区、Kickoff、Masters、Champions
  - CS2：Major、IEM、ESL、BLAST、PGL、StarLadder、EWC 等
- 不使用模拟数据；接口失败时明确报错

## 获取数据 Token

前往 <https://www.pandascore.co/> 注册并复制 API Token。免费方案可以查询基础赛程和赛果。

## 本地运行

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .streamlit\secrets.toml.example .streamlit\secrets.toml
streamlit run app.py
```

然后在 `.streamlit/secrets.toml` 中填入真实 Token。

## 部署到 Streamlit Cloud

1. 把本目录中的全部文件上传到 GitHub 仓库根目录。
2. 打开 <https://share.streamlit.io/>，选择仓库、`main` 分支和 `app.py`。
3. 在应用的 **Settings → Secrets** 中填写：

```toml
PANDASCORE_TOKEN = "你的Token"
```

4. 保存并重新启动应用。

请勿把真实 `.streamlit/secrets.toml` 上传到 GitHub；`.gitignore` 已排除该文件。

## 测试

```bash
pytest -q
```
