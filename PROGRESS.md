# 项目进度与里程碑记录（Commodity-to-EPS Nowcasting）

> 协作模式：主导架构、契约锁定与独立代码审计（Gemini） + 契约编码与单测实现（Codex CLI，基于独立 git worktree 隔离）

## 当前阶段总览
- [x] **Phase 0：环境、仓库与本地数据核验**（已完成）
  - [x] 读取 `项目规划.md` 并完成本地 Python / Git 环境核查
  - [x] 初始化本地 Git 仓库（`main` 分支）、`.gitignore` 与 `PROGRESS.md`
  - [x] 盘点 `/Users/houjinwei/Desktop/量化/量化数据/QDCData`（84 个本地 Parquet 数据集，更新至 2026-12-14），锁定三套代码规范、`report_rc.np` 万元口径、`income` YTD 累计口径、`preann` 指标过滤与 `income_delisted/2022.parquet` 中文列名适配规则
  - [x] 基于 Python 3.10.6 创建独立 `.venv` 并安装全套依赖（`duckdb`, `pandas`, `pyarrow`, `pydantic`, `pyyaml`, `pytest`, `statsmodels`, `scikit-learn`）
  - [x] 关联远程 GitHub 仓库并完成首次推送（`serendipity-0125/commodity-to-eps-nowcasting`，`main -> origin/main`）
- [x] **Phase 1 + Phase 2 今晚 MVP：数据底座、PIT 防前视与 3 只标杆股垂直切片**（已独立审计通过并合并进 `main`，commit `3f93efb`）
  - [x] 初始化目录骨架、`pyproject.toml` 与 `config/*.yaml`
  - [x] 搭建 DuckDB 6 表 PIT 仓库 Schema 与本地 `QDCData` ETL（含 2022 退市利润表中文列名适配）
  - [x] 实现 `pit_aligner.py`（含 YTD→单季严格 PIT 差分与双端延迟生效处理）并通过全量防前视测试
  - [x] 实现 `domain_hygiene.py`（4 组可插拔消融开关）、`profit_engine.py`（3 大模板 + QP 滞后）与 `residual_calibrator.py`（冻结历史特征的滚动 8 季 Huber 校准）
  - [x] 独立复跑 3 条验收命令与 29 项单元测试全绿，合并进 `main` 并清理临时 worktree
  - **MVP 实测基线（2022Q1–2026Q3，每家 19 季，18 个有效方向样本）**：
    - 紫金矿业（`601899.SH`）：QP 0d Rank Corr `0.879` / MAPE `16.90%`；QP 20d Rank Corr `0.902` / 方向胜率 `66.67%`
    - 江西铜业（`600362.SH`）：QP 20d 显著优于 QP 0d（MAPE `14.31% → 11.63%`，方向胜率 `55.56% → 66.67%`，Rank Corr `0.268 → 0.382`）
    - 中国铝业（`601600.SH`）：方向胜率 `72.22%`（QP 0d），但 MAPE 偏高（`47%–48%`），审计确认主因是 `PALUMUSDM` 为月频且延迟至 M+2，且尚未接入国内日频铝价、氧化铝与电价成本序列
- [x] **Phase 3：扩池（申万有色 205 → 全上游周期 926）与双轨回测**（已独立审计通过并合并进 `main`，commit `dc023be`）
  - [x] 新增 `config/product_rules.yaml` 与 `src/etl/profile_builder.py`，完成四行业历史成分去重 926 只（921 只有行情，481 只具备有效物理映射，3,948 条 PIT 映射记录）的自动建仓与 `COAL_AU` 接入，实测核验 `circulating_market_cap` 单位为人民币元
  - [x] 实现 `src/nowcast/implied_sue.py`（年度一致预期 PIT 滚算隐含单季预期 + 60 日动量正交化 `Unpriced_Nowcast_Gap`）与 `src/nowcast/midas_baseline.py`（纯统计混频 Ridge 对照组，IS 选参、OOS 严格冻结）
  - [x] 实现双轨回测（`src/backtest/event_study_pead.py` 有色核心池事件驱动 + `src/backtest/cross_sectional.py` 全上游周期横截面回测）与五组消融实验 `src/backtest/ablation.py`
  - [x] 独立代码审计（零前视泄露、零越界修改、移除 222MB `.duckdb` 误追踪并更新 `.gitignore`）与全量 **44 项 `pytest` 单测全绿**（29 原有 + 15 新增），合并进 `main` 并清理临时 worktree
  - **Phase 3 实证核心发现（OOS 2024H2–2026Q4，30 bps 单边成本）**：
    - **轨道 A（有色核心池事件驱动，10 个 OOS 季度）**：正交化 `Unpriced Nowcast Gap` 改善了原始 `Implied SUE` 的表现（方向 Hit Rate `59.47% → 61.14%`，多空毛 CAR `-0.81% → +1.37%`，扣费后净 CAR `+0.17%`，Sharpe `0.066`），但扣费后净超额仍较薄。
    - **轨道 B & 五组消融（全上游周期同口径 matched 样本）**：底层物理模板 `M0–M3` 尚未表现出稳定的 OOS 横截面选股能力（月频净年化 `-5.29%` 至 `-8.29%`，季频 `-1.99%` 至 `-15.71%`），而统计对照组 **`M4 MIDAS-Ridge`** 在同口径下显著领先（月频净年化 `+3.73%` / Sharpe `0.492` / Rank IC `0.0162` / ICIR `0.904`；季频净年化 `+7.36%` / Sharpe `0.672`；全样本 native 季频单调性达 `1.0`、Sharpe `0.740`、最大回撤 `-4.30%`）。
    - **根因诊断**：(1) 宽口径周期池中 6 种基本金属/铁矿仍采用 M+2 延迟的月频国际序列，且占池约 70% 的基础化工暂以原油/天然气代理周期，导致物理公式存在显著代理噪声；(2) 月频 `20x–22x` 高换手产生约 `6.1%–6.7%` 年化交易成本拖累（如 `M0` OOS 月频毛多空 `+0.86%`、Rank IC `+0.0086`、单调性 `0.80`，但被换手费率拖入负收益）；(3) 动量正交化在有色财报窗口有效剥离已定价预期，但在全周期横截面叠加含噪物理信号后反而引入了逆动量拖累。
- [ ] **Phase 4：分状态归因与机构级 PDF 报告**
  - [ ] 牛市/震荡/熊市三阶段归因与 3 个典型个股深度复盘
  - [ ] 生成 8–10 页研究报告并整理 GitHub 交付展示

## 变更日志（Changelog）
- **2026-12-14 18:42**：初始化本地 Git 仓库（`main` 分支，基线 `b4c58b9`），建立 `.gitignore` 与 `PROGRESS.md`。
- **2026-12-14 19:18**：完成本地 `QDCData` 核验、Python 3.10 `.venv` 安装、隔离分支创建与今晚 MVP 任务书落盘（`2c778dc`）。
- **2026-12-14 19:40**：完成 Phase 1 + Phase 2 MVP 独立代码审计与 29 项 `pytest` 复测（零前视泄露、零越界修改），提交并合并至 `main`（`e29fea5` / `3f93efb`），清理临时 worktree。
- **2026-12-14 21:05**：完成 Phase 3 全上游周期扩池、Implied SUE、MIDAS-Ridge 与双轨消融回测的独立审计与 44 项 `pytest` 复测，修正 `.gitignore` 屏蔽全部 `*.duckdb`，合并至 `main`（`dc023be`）并清理临时 worktree。
