# 项目进度与里程碑记录（Commodity-to-EPS Nowcasting）

> 协作模式：主导架构、契约锁定与独立代码审计（Gemini） + 契约编码与单测实现（Codex CLI，在 `.worktrees/phase1-pit-warehouse` 隔离分支执行）

## 当前阶段总览
- [x] **Phase 0：环境、仓库与本地数据核验**（已完成）
  - [x] 读取 `项目规划.md` 并完成本地 Python / Git 环境核查
  - [x] 初始化本地 Git 仓库（`main` 分支）、`.gitignore` 与 `PROGRESS.md`
  - [x] 盘点 `/Users/houjinwei/Desktop/量化/量化数据/QDCData`（84 个本地 Parquet 数据集，更新至 2026-12-14），锁定三套代码规范、`report_rc.np` 万元口径、`income` YTD 累计口径与 `preann` 指标过滤规则
  - [x] 基于 Python 3.10.6 创建独立 `.venv` 并安装全套依赖（`duckdb`, `pandas`, `pyarrow`, `pydantic`, `pyyaml`, `pytest`, `statsmodels`, `scikit-learn`）
  - [x] 切出隔离分支 `feat/phase1-pit-warehouse`（`.worktrees/phase1-pit-warehouse`）并输出今晚 MVP 任务书 `.codex_briefs/tonight_mvp_brief.md`
  - [ ] 关联远程 GitHub 仓库（待本机终端执行 `gh repo create`）
- [/] **Phase 1 + Phase 2 今晚 MVP（已交付 Codex 实现，待审计验收）**
  - [ ] 初始化目录骨架、`pyproject.toml` 与 `config/*.yaml`
  - [ ] 搭建 DuckDB 6 表 PIT 仓库 Schema 与本地 `QDCData` ETL（3 只标杆股：紫金矿业、中国铝业、江西铜业）
  - [ ] 实现 `pit_aligner.py`（含 YTD→单季 PIT 差分）并通过 `tests/test_pit_no_lookahead.py`
  - [ ] 实现 `domain_hygiene.py`（4 组消融开关）、`profit_engine.py`（3 大模板 + QP 滞后）与 `residual_calibrator.py`（滚动 Huber 校准）
  - [ ] 跑通 `benchmark_runner.py` 输出 3 只标杆股 2022Q1–2026Q3 现报实测表并通过 `tests/test_profit_engine.py`
- [ ] **Phase 3：扩池（申万有色 205 → 全上游周期 950）与双轨回测**
  - [ ] 结合 `cn_revenue_segment` + 财报附注 LLM 辅助抽取批量构建 `company_profile_pit`
  - [ ] 实现 `implied_sue.py`、`event_study_pead.py`、`cross_sectional.py` 及 4 组消融实验 + `MIDAS-Ridge` 对照组
- [ ] **Phase 4：分状态归因与机构级 PDF 报告**
  - [ ] 牛市/震荡/熊市三阶段归因与 3 个典型个股深度复盘
  - [ ] 生成 8–10 页研究报告并整理 GitHub README

## 变更日志（Changelog）
- **2026-12-14 18:42**：初始化本地 Git 仓库（`main` 分支，基线 `b4c58b9`），建立 `.gitignore` 与 `PROGRESS.md`。
- **2026-12-14 19:18**：完成本地 `QDCData` 核验、Python 3.10 `.venv` 安装、隔离分支 `.worktrees/phase1-pit-warehouse` 创建，以及今晚 MVP 任务书 `.codex_briefs/tonight_mvp_brief.md` 落盘，等待 Codex 实施与后续独立审计。
