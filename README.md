# repo-radar

每天自动收集 GitHub 上项目的 star 数据，每周一挑出一周里涨得最快、值得关注的项目，
存成一期周报并开一个 Issue。全部跑在 GitHub Actions 上，不需要自己的服务器。

不限领域和语言，重点关注三个方向：**AI**、**区块链**、**科学**。周报里这三个方向各占一栏，
其余领域放在“其他值得一看”。

<!-- latest-report:start -->
最新一期：[2026-W53](reports/2026-W53.md)
<!-- latest-report:end -->

## 怎么运作

1. **每天 09:17（东京时间）收集一次**（`.github/workflows/radar.yml`）
   - 用 GitHub 搜索接口跑 `radar.yaml` 里的搜索：本周新建、30 天内新建、近期活跃的大项目，
     以及三个重点方向每个 topic 各两条（近期活跃的、90 天内新建的）。
   - 已经在跟踪、但今天没搜到的项目，用 GraphQL 一次 100 个刷新 star 数。
   - 每个项目每天记一次 star 数，存在 `data/state.json`，跑完提交回仓库。
     45 天没出现在搜索结果里的项目不再跟踪，总数上限 6000。
2. **每周一出周报**（那天没跑成的话周二、周三补出）
   - 一周增长 = 今天的 star 数 − 7 天前的 star 数。7 天内新建的项目，增长就是全部 star 数。
     数据间隔不正好 7 天时按比例折算，报告里标 ≈。
   - 分数 = log(1 + 周增长) × 相对增长加成（最多 ×1.5）× 活跃度 × 新鲜度，
     取对数是为了不让大项目把小而快的项目全挤掉。细节见 `radar/score.py` 开头。
   - 排除 fork、已归档、空仓库，以及疑似刷星的项目：star 多但几乎没人 fork、
     仓库只有一个 README、或者增长很大但 60 天没有提交。
   - 报过的项目 4 周内不再报，除非这周的增长达到上次的 3 倍（标“再次上榜”）。
   - 周报存到 `reports/2026-W53.md` 这样的文件，同时开一个带 `weekly-report` 标签的 Issue，
     GitHub 会按你的通知设置提醒你。

## 常用操作

- **改关注方向、门槛、条数**：改 `radar.yaml` 后提交，下次运行生效。
- **马上跑一次**：仓库的 Actions 页 → radar → Run workflow。勾上“这次也出周报”会立即出一期，
  不管是否到期、数据够不够（数据不足 7 天时增长是估算值）。
- **不想报某个项目或某个作者**：加到 `radar.yaml` 的 `exclude`。

## 费用和限制

- 公开仓库跑 Actions 免费，用的是 Actions 自带的 `GITHUB_TOKEN`，不需要另配密钥。
- 每天约 80 次搜索请求，间隔 3 秒，一次运行大约 5 分钟。
- GitHub 的定时任务可能晚几分钟到几十分钟才启动。
- 搜索接口每条语句最多给 1000 条结果，所以中等规模、又不属于新项目或重点 topic 的老项目，
  只有在某天被搜到以后才开始跟踪。
- 仓库公开，周报和 Issue 所有人都看得到。

## 本地运行

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m pytest -q
export GITHUB_TOKEN=...            # 或写在 config.local.yaml 的 env 里（不进仓库）
.venv/bin/python -m radar -v collect
.venv/bin/python -m radar report --dry-run   # 只打印，不写文件
```

## 代码

| 文件 | 内容 |
|---|---|
| `radar/config.py` | 读取和校验 `radar.yaml` |
| `radar/github.py` | 搜索、批量刷新、开 Issue；限流时按响应头等待重试 |
| `radar/state.py` | 跟踪列表和每日快照 |
| `radar/score.py` | 周增长、打分、排除、分栏 |
| `radar/report.py` | 周报 Markdown（别人写的简介会先去掉 @提及、#编号和链接，免得打扰别的仓库） |
| `radar/__main__.py` | 命令行：`collect`、`report`、`daily`、`publish` |
| `radar/storage.py`、`radar/clock.py` | 沿用 shopkit 的原子写文件和可固定的时钟 |
