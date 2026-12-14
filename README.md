# Commodity-to-EPS Nowcasting（上游周期高频盈利现报与业绩超预期模型）

> **Point-in-Time (PIT) Fundamental-Quantitative Pipeline for A-Share Non-Ferrous Metals & Upstream Cyclicals**

## 1. 研究背景与核心逻辑

在 A 股有色金属及上游周期板块中，卖方一致预期（Consensus EPS）存在显著的**更新滞后性与锚定效应**：期货与现货商品价格每日剧烈波动，而卖方盈利预测往往集中在季报前后更新。与此同时，上游资源与冶炼企业的当季利润在物理与会计结构上高度可算：

$$\widehat{GM}_{i,q}(t) = \sum_{k \in \mathcal{K}_i} \Big(\bar{P}_{k,q}(t; \text{QP}) - C_{i,k}\Big) \cdot Q^{\text{est}}_{i,k,q} \cdot (1 - \lambda h_{i,k})$$

本项目搭建了一套**严格 Point-in-Time（零前视偏差）**的基本面量化工程框架，涵盖 DuckDB 6 表 PIT 仓库、全上游周期（有色/煤炭/钢铁/基础化工，926 只历史成分股）自动产品映射、行业脏点清洗（矿产 vs 外购冶炼分离、套保钝化、副产品冲减、贸易营收剔除）、滚动 Huber 校准、年度一致预期转隐含单季 `Implied SUE` / `Unpriced Nowcast Gap` 构造、纯统计混频 `MIDAS-Ridge` 对照组，以及财报季事件驱动与大样本横截面双轨回测体系。

## 2. 系统架构与仓库结构

```text
.
├── config/
│   ├── universe.yaml                    # 股票池与本地 QDCData Parquet 路径配置
│   ├── commodity_mapping.yaml           # 商品原始单位 → 人民币/吨(克) 换算与频率规则
│   ├── product_rules.yaml               # 上游四行业分产品正则映射与矿产/价差/冶炼分类规则
│   └── backtest.yaml                    # IS/OOS 切分、滚动校准期、QP 滞后与交易成本参数
├── data/
│   └── mapping/
│       └── benchmark_3_profile_pit.csv  # 3 只标杆股 PIT 基线映射表（源自公开年报披露）
├── src/
│   ├── warehouse/
│   │   └── schema.py                    # DuckDB 6 张核心 PIT 表 Schema（幂等建表）
│   ├── etl/
│   │   ├── symbols.py                   # 证券代码标准化（.XSHG/.XSHE/6位 → .SH/.SZ/.BJ）
│   │   ├── profile_builder.py           # 分产品主营收入 PIT 自动映射（剔除贸易与父子重复）
│   │   └── qdc_loader.py                # 本地 Parquet ETL（支持 benchmark / nonferrous / cyclicals）
│   ├── cleaning/
│   │   ├── pit_aligner.py               # 严格 PIT 查询引擎（ASOF / 次日生效 / YTD 差分转单季）
│   │   └── domain_hygiene.py            # 4 组可插拔行业脏点清洗开关（Pydantic 配置）
│   ├── nowcast/
│   │   ├── profit_engine.py             # 3 大物理模板（纯资源矿/成本价差/冶炼加工费）+ QP 滞后
│   │   ├── residual_calibrator.py       # 冻结历史特征的过去 8 季滚动 Huber 回归校准
│   │   ├── implied_sue.py               # 年度研报 PIT 滚算隐含单季预期与动量正交化 Gap
│   │   ├── midas_baseline.py            # 混频 Ridge 统计对照组（IS 选参、OOS 严格冻结）
│   │   └── benchmark_runner.py          # 3 只标杆股 2022Q1–2026Q3 端到端垂直切片验证
│   └── backtest/
│       ├── event_study_pead.py          # 轨道 A：有色核心池财报季事件驱动（PEAD）回测
│       ├── cross_sectional.py           # 轨道 B：全上游周期月频/季频五分层横截面回测
│       └── ablation.py                  # M0–M4 五组消融实验（同口径 matched & 全样本 native）
├── tests/
│   ├── test_pit_no_lookahead.py         # PIT 防前视、代码规范、YTD 差分与真实库单测
│   ├── test_profit_engine.py            # 模板计算、脏点开关、Huber 窗口与未来篡改检验
│   └── test_phase3_sue_backtest.py      # FY 滚算、正交化、MIDAS 冻结、换手与收益勾稽单测
├── PROGRESS.md                          # 分阶段项目里程碑与变更日志
└── 项目规划.md                           # 完整研究框架与四阶段路线图
```

## 3. 严格 PIT 防前视工程规范

本项目将“零未来信息泄露”作为最高优先级约束，并在 `tests/` 中固化为 **44 项自动化单元测试**：

- **次一交易日生效**：所有季报、业绩快报、业绩预告、分产品映射及研报更新统一映射为 `effective_date = next_open_trading_day(ann_date)`，杜绝盘中偷价。
- **披露优先级与单季差分**：同一报告期严格按 `FORMAL > EXPRESS > PREANN` 优先级取数；利润表累计值（YTD）差分为单季时，强制两期同为 `FORMAL` 且取两期 `effective_date` 较大值。
- **历史特征冻结与样本外隔离**：滚动 Huber 校准的历史毛利冻结于原始截断日；`MIDAS-Ridge` 正则系数仅在样本内（IS）选择并在样本外（OOS）严格冻结；IS 与 OOS 交界前强制平仓，杜绝跨界泄露。
- **真实库未来篡改检验（Perturbation Test）**：直接在真实 DuckDB 内存副本上将截断日之后的财报、成本映射和商品价格全部翻倍，验证截断日及之前的预测结果逐位一致。

## 4. 实证结果与深度归因

### 4.1 标杆股盈利现报精度（2022Q1–2026Q3，每家 19 季）

在每季度结束后首个交易日（正式季报公告前）运行严格 PIT 现报（18 个有效方向比较样本）：

| 标的 | 模板类型 | 作价期滞后 (QP) | 方向准确率 | MAPE 中位数 | Spearman Rank 相关 |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **紫金矿业 (`601899.SH`)** | `PURE_MINER`（矿产铜+金） | 0d | 66.67% | **16.90%** | 0.879 |
| **紫金矿业 (`601899.SH`)** | `PURE_MINER`（矿产铜+金） | 20d | 66.67% | 18.16% | **0.902** |
| **江西铜业 (`600362.SH`)** | `SMELTER_FEE`（自产+外购冶炼） | 0d | 55.56% | 14.31% | 0.268 |
| **江西铜业 (`600362.SH`)** | `SMELTER_FEE`（自产+外购冶炼） | 20d | **66.67%** | **11.63%** | **0.382** |
| **中国铝业 (`601600.SH`)** | `COST_SPREAD`（电解铝） | 0d | **72.22%** | 48.67% | 0.540 |
| **中国铝业 (`601600.SH`)** | `COST_SPREAD`（电解铝） | 20d | 61.11% | 47.05% | 0.540 |

### 4.2 全上游周期五组消融实验（OOS 2024H2–2026Q4，30 bps 单边成本）

全上游周期四行业历史成分去重共 **926 只**（921 只有行情，481 只具备有效物理映射，3,948 条 PIT 映射记录）。下表展示 **同口径匹配样本（matched）** 下五组模型在样本外（29 个月 / 9 个完整季度）的净多空表现：

| 消融模型 | 月频 Rank IC | 月频 ICIR | 月频毛多空 | 月频年化换手 | 月频净年化 | 季频净年化 | 季频 Sharpe |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `M0_Baseline`（原始物理模型） | `+0.0086` | `+0.506` | `+0.86%` | `20.53x` | `-5.29%` | `-1.99%` | `-0.233` |
| `M1_SmelterSplit`（+ 冶炼拆分/剔贸易） | `-0.0005` | `-0.027` | `-1.49%` | `20.05x` | `-7.51%` | `-3.98%` | `-0.626` |
| `M2_HedgeAndByproduct`（+ 套保/副产品） | `+0.0012` | `+0.068` | `+0.17%` | `20.05x` | `-5.85%` | `-6.84%` | `-1.109` |
| `M3_Full_UnpricedGap`（+ 动量正交化） | `-0.0003` | `-0.014` | `-1.81%` | `21.62x` | `-8.29%` | `-15.71%` | `-1.222` |
| **`M4_MIDAS_Ridge`（纯统计混频对照）** | **`+0.0162`** | **`+0.904`** | **`+10.74%`** | `23.35x` | **`+3.73%`** | **`+7.36%`** | **`+0.672`** |

> 在全样本原生覆盖（`native`，4,986 条季度观测，无需物理映射过滤）下，`M4_MIDAS_Ridge` 季频 OOS 五分层单调性达到 **`1.00`**，Rank IC `+0.0178`（ICIR `+0.694`），扣费后净年化 `+4.77%`，Sharpe **`0.740`**，最大回撤 `-4.30%`。

### 4.3 轨道 A：有色核心池财报季事件驱动（OOS，10 个季度，898 观测）

| 信号 | 方向 Hit Rate | 多空毛 CAR | 扣费后净 CAR（30 bps） | 净年化超额 | Sharpe |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `implied_sue` | 59.47% | `-0.81%` | `-2.01%` | `-8.02%` | `-0.667` |
| **`unpriced_nowcast_gap`** | **61.14%** | **`+1.37%`** | **`+0.17%`** | **`+0.70%`** | **`+0.066`** |

### 4.4 实证根因诊断（为什么 `MIDAS-Ridge` 跑赢物理模板？）

1. **大样本代理价格噪声**：在宽口径周期池中，铝/锌/铅/镍/锡/铁矿 6 种商品暂使用国际月频序列（保守延迟至 `M+2`），且占总池约 70% 的基础化工暂以原油（`CL`）/天然气（`NG`）代理周期而非真实化工品现货价差；这导致物理公式在铜/金矿之外存在显著测量误差，而 `MIDAS-Ridge` 通过正则化回归直接从日/周频市场与商品收益中自适应学习个股有效暴露，屏蔽了失真映射。
2. **高换手成本拖累**：月频换手高达 `20x–23x/年`，30 bps 单边成本对应约 `6%–7%` 年化费率拖累。`M0` OOS 月频毛多空为正（`+0.86%`，单调性 `0.80`），但仍被高换手成本完全吞噬。
3. **正交化的场景边界**：在有色核心池财报窗口内，剥离过去 60 日动量（`Unpriced Nowcast Gap`）确实有效分离了未定价基本面预期（OOS 多空毛 CAR 由 `-0.81%` 翻正至 `+1.37%`）；但在噪声更高的全周期横截面中，对含噪物理信号强行做动量正交化反而引入了逆动量（反趋势）暴露。

## 5. 快速复现

```bash
# 1. 创建虚拟环境并安装依赖（推荐 Python 3.10+）
python3 -m venv .venv
.venv/bin/pip install -e ".[test]"

# 2. 运行全量 PIT 防前视、盈利引擎与回测单测（44 passed）
.venv/bin/pytest -v tests/test_pit_no_lookahead.py tests/test_profit_engine.py tests/test_phase3_sue_backtest.py

# 3. 标杆股 MVP 流水线（2022Q1–2026Q3）
.venv/bin/python -m src.etl.qdc_loader --benchmark --db-path data/pit_warehouse.duckdb
.venv/bin/python -m src.nowcast.benchmark_runner --db-path data/pit_warehouse.duckdb

# 4. 全上游周期 PIT 建仓与双轨/消融回测
.venv/bin/python -m src.etl.qdc_loader --cyclicals --db-path data/pit_warehouse_cyclicals.duckdb
.venv/bin/python -m src.backtest.event_study_pead --db-path data/pit_warehouse_cyclicals.duckdb
.venv/bin/python -m src.backtest.cross_sectional --db-path data/pit_warehouse_cyclicals.duckdb
.venv/bin/python -m src.backtest.ablation --db-path data/pit_warehouse_cyclicals.duckdb
```

## 6. 项目路线图（详见 `PROGRESS.md`）

- [x] **Phase 0–2**：DuckDB PIT 6 表仓库、本地异构 Parquet ETL、严格 PIT 对齐引擎、4 组行业脏点开关、三大物理现报模板、滚动 Huber 校准、3 股垂直切片实测与 29 项自动化测试。
- [x] **Phase 3**：全上游周期（926 只）自动产品映射建仓、`Implied SUE` / `Unpriced Nowcast Gap`、`MIDAS-Ridge` 统计对照组、轨道 A/B 双轨回测、M0–M4 五组消融实验与 44 项自动化测试。
- [ ] **Phase 4**：牛市/震荡/熊市三阶段归因、典型成功与失败个股深度复盘、生成机构级 PDF 研究报告（以及按需接入国内日频期货/氧化铝/化工品现货价差数据）。
