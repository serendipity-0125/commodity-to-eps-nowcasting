# 项目进度与里程碑记录（Commodity-to-EPS Nowcasting）

> 协作模式：主导架构与代码审计（Gemini） + 契约编码与单测实现（Codex CLI，基于独立 git worktree 隔离）

## 当前阶段总览
- [ ] **Phase 0：环境与仓库初始化**（进行中）
  - [x] 读取 `项目规划.md` 并完成本地环境核查
  - [x] 初始化本地 Git 仓库、`.gitignore` 与 `PROGRESS.md`
  - [ ] 关联远程 GitHub 仓库
  - [ ] 读取 `/Users/houjinwei/Desktop/量化/量化数据` 锁定实际数据源与字段映射
  - [ ] 基于 Python 3.10.6 创建 `.venv` 并安装核心依赖
- [ ] **Phase 1：数据底座与 PIT 框架（今晚 MVP）**
  - [ ] 初始化目录骨架、`pyproject.toml` 与 `config/*.yaml`
  - [ ] 搭建 DuckDB PIT 数据仓库 Schema（`trade_calendar` / `mkt_daily` / `commodity_daily` / `fin_quarterly_pit` / `company_profile_pit` / `consensus_pit`）
  - [ ] 实现数据源 ETL 适配层并导入 3 只标杆股（紫金矿业、中国铝业、江西铜业）最小闭环数据
  - [ ] 实现 `src/cleaning/pit_aligner.py` 并通过 `tests/test_pit_no_lookahead.py` 全量防前视测试
- [ ] **Phase 2：核心现报引擎与标杆股验证**
  - [ ] 实现 `domain_hygiene.py`（4 组可插拔行业脏点开关）
  - [ ] 实现 `profit_engine.py`（3 大物理模板 + QP 滞后窗口）与 `residual_calibrator.py`（滚动 Huber 校准）
  - [ ] 输出 3 只标杆股 `Nowcast NP vs Actual NP` 拟合误差与复盘
- [ ] **Phase 3：扩池（申万有色 130 → 全上游周期 500+）与双轨回测**
  - [ ] 财报附注 LLM 辅助抽取与人工抽检
  - [ ] `implied_sue.py` + `event_study_pead.py` + `cross_sectional.py` + 消融实验
- [ ] **Phase 4：分状态归因与机构级 PDF 报告**
  - [ ] 牛市/震荡/熊市三阶段归因与 3 个典型个股深度复盘
  - [ ] 生成 8–10 页研究报告并整理 GitHub README

## 变更日志（Changelog）
- **2026-12-14**：初始化本地 Git 仓库（`main` 分支），建立 `.gitignore` 与项目进度追踪文件 `PROGRESS.md`。
