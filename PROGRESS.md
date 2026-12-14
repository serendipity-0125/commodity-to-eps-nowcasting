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
- [/] **Phase 3：扩池（申万有色 205 → 全上游周期 950）与双轨回测**（已核验数据基线、切出 `feat/phase3-sue-backtest` 隔离分支并交付任务书 `.codex_briefs/phase3_brief.md`）
  - [ ] 将 `qdc_loader.py` 硬编码 3 股映射重构为 `config/product_rules.yaml` + `profile_builder.py` 自动映射（过滤贸易营收、按毛利率自动分离矿产/冶炼），接入 `COAL_AU` 煤炭价格并预留国内日频期货接口
  - [ ] 实现 `implied_sue.py`（含 PIT 年度研报转隐含单季一致预期与 `Unpriced_Nowcast_Gap`）、`midas_baseline.py`（纯统计混频对照组）
  - [ ] 实现双轨回测（`event_study_pead.py` 有色财报季事件驱动 + `cross_sectional.py` 全上游周期大样本横截面 IS/OOS 回测）与 5 组消融实验 `ablation.py`
- [ ] **Phase 4：分状态归因与机构级 PDF 报告**
  - [ ] 牛市/震荡/熊市三阶段归因与 3 个典型个股深度复盘
  - [ ] 生成 8–10 页研究报告并整理 GitHub README

## 变更日志（Changelog）
- **2026-12-14 18:42**：初始化本地 Git 仓库（`main` 分支，基线 `b4c58b9`），建立 `.gitignore` 与 `PROGRESS.md`。
- **2026-12-14 19:18**：完成本地 `QDCData` 核验、Python 3.10 `.venv` 安装、隔离分支创建与今晚 MVP 任务书落盘（`2c778dc`）。
- **2026-12-14 19:40**：完成 Phase 1 + Phase 2 MVP 独立代码审计与 29 项 `pytest` 复测（零前视泄露、零越界修改），提交并合并至 `main`（`e29fea5` / `3f93efb`），清理临时 worktree。
