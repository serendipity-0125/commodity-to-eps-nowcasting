# Commodity-to-EPS Nowcasting（上游周期高频盈利现报与业绩超预期模型）

> **Point-in-Time (PIT) Fundamental-Quantitative Pipeline for A-Share Non-Ferrous Metals & Upstream Cyclicals**

## 1. 研究背景与核心逻辑

在 A 股有色金属及上游周期板块中，卖方一致预期（Consensus EPS）存在显著的**更新滞后性与锚定效应**：期货与现货商品价格每日剧烈波动，而卖方盈利预测往往集中在季报前后更新。与此同时，上游资源与冶炼企业的当季利润在物理与会计结构上高度可算：

$$\widehat{GM}_{i,q}(t) = \sum_{k \in \mathcal{K}_i} \Big(\bar{P}_{k,q}(t; \text{QP}) - C_{i,k}\Big) \cdot Q^{\text{est}}_{i,k,q} \cdot (1 - \lambda h_{i,k})$$

本项目搭建了一套**严格 Point-in-Time（零前视偏差）**的基本面量化工程框架，将高频商品/原料价格、分产品主营结构、行业脏点清洗（矿产 vs 外购冶炼分离、套期保值钝化、副产品冲减、停产掩码）与滚动稳健回归校准（Huber Regression）结合，在季报与业绩预告落地前实时滚算单季盈利，为构造 `Implied SUE` 与财报季事件驱动策略提供可复现的底层引擎。

## 2. 系统架构与仓库结构

```text
.
├── config/
│   ├── universe.yaml               # 股票池与本地数据路径配置
│   ├── commodity_mapping.yaml      # 商品原始单位 → 人民币/吨(克) 换算与频率规则
│   └── backtest.yaml               # 回测窗口、滚动校准期与作价期滞后参数 (QP lag)
├── data/
│   └── mapping/
│       └── benchmark_3_profile_pit.csv  # 标杆股 PIT 基线映射表（源自公开年报披露）
├── src/
│   ├── warehouse/
│   │   └── schema.py               # DuckDB 6 张核心 PIT 表 Schema（幂等建表）
│   ├── etl/
│   │   ├── symbols.py              # 证券代码标准化（.XSHG/.XSHE/6位 → .SH/.SZ/.BJ）
│   │   └── qdc_loader.py           # 本地 Parquet 仓库 ETL（含跨年异构 Schema 适配）
│   ├── cleaning/
│   │   ├── pit_aligner.py          # 严格 PIT 查询引擎（ASOF / 次日生效 / YTD 差分转单季）
│   │   └── domain_hygiene.py       # 4 组可插拔行业脏点清洗开关（Pydantic 配置）
│   └── nowcast/
│       ├── profit_engine.py        # 3 大物理模板（纯资源矿/成本价差/冶炼加工费）+ QP 滞后
│       ├── residual_calibrator.py  # 冻结历史特征的过去 8 季滚动 Huber 回归校准
│       └── benchmark_runner.py     # 3 只标杆股 2022Q1–2026Q3 端到端垂直切片验证
├── tests/
│   ├── test_pit_no_lookahead.py    # PIT 防前视、代码规范、YTD 差分、预告优先级与真实库单测
│   └── test_profit_engine.py       # 模板计算、脏点开关、Huber 窗口与真实库未来篡改检验
├── PROGRESS.md                     # 分阶段项目里程碑与变更日志
└── 项目规划.md                      # 完整研究框架与四阶段路线图
```

## 3. 严格 PIT 防前视工程规范

本项目将“零未来信息泄露”作为最高优先级约束，并在 `tests/` 中固化为 **29 项自动化单元测试**：

- **次一交易日生效**：所有季报、业绩快报、业绩预告及公司映射更新统一映射为 `effective_date = next_open_trading_day(ann_date)`，杜绝盘中偷价。
- **披露优先级与单季差分**：同一报告期严格按 `FORMAL > EXPRESS > PREANN` 优先级取数；利润表累计值（YTD）差分为单季时，强制两期同为 `FORMAL` 且取两期 `effective_date` 较大值，防止前季迟报引发前视。
- **历史特征冻结**：滚动 Huber 校准所使用的历史估算毛利 `gm` 均冻结于各自原始截断日 `as_of`，不随后续年报更新回写。
- **真实库未来篡改检验（Perturbation Test）**：`test_actual_warehouse_future_mutations` 直接在真实 `pit_warehouse.duckdb` 内存副本上将截断日之后的财报、成本映射和商品价格全部翻倍，验证截断日及之前的预测结果逐位一致。

## 4. MVP 实测基线（2022Q1–2026Q3，3 只标杆股）

在每季度结束后首个交易日（正式季报公告前）运行严格 PIT 现报，覆盖 3 只分别代表三大物理模板的有色龙头（每家 19 个季度，18 个有效方向比较样本）：

| 标的 | 模板类型 | 作价期滞后 (QP) | 方向准确率 | MAPE 中位数 | Spearman Rank 相关 |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **紫金矿业 (`601899.SH`)** | `PURE_MINER`（矿产铜+金） | 0d | 66.67% | **16.90%** | 0.879 |
| **紫金矿业 (`601899.SH`)** | `PURE_MINER`（矿产铜+金） | 20d | 66.67% | 18.16% | **0.902** |
| **江西铜业 (`600362.SH`)** | `SMELTER_FEE`（自产+外购冶炼） | 0d | 55.56% | 14.31% | 0.268 |
| **江西铜业 (`600362.SH`)** | `SMELTER_FEE`（自产+外购冶炼） | 20d | **66.67%** | **11.63%** | **0.382** |
| **中国铝业 (`601600.SH`)** | `COST_SPREAD`（电解铝） | 0d | **72.22%** | 48.67% | 0.540 |
| **中国铝业 (`601600.SH`)** | `COST_SPREAD`（电解铝） | 20d | 61.11% | 47.05% | 0.540 |

> **误差诊断与迭代方向**：紫金矿业排序相关性达 `0.902`；江西铜业引入 20 天作价期滞后后 MAPE 与方向胜率同步改善；中国铝业误差偏高主要源于 MVP 阶段铝价暂用月频国际序列（且保守延迟至 `M+2`），且尚未接入国内日频氧化铝与工业电价成本端序列——这是 Phase 3 接入国内高频价差后的首要优化目标。

## 5. 快速复现

```bash
# 1. 创建虚拟环境并安装依赖（推荐 Python 3.10+）
python3 -m venv .venv
.venv/bin/pip install -e ".[test]"

# 2. 构建 3 只标杆股 PIT DuckDB 仓库（需在 config/universe.yaml 配置本地 Parquet 路径）
.venv/bin/python -m src.etl.qdc_loader --benchmark --db-path data/pit_warehouse.duckdb

# 3. 运行全量 PIT 防前视与引擎单测（29 passed）
.venv/bin/pytest -v tests/test_pit_no_lookahead.py tests/test_profit_engine.py

# 4. 运行 3 只标杆股 2022Q1–2026Q3 垂直切片回测
.venv/bin/python -m src.nowcast.benchmark_runner --db-path data/pit_warehouse.duckdb
```

## 6. 项目路线图（详见 `PROGRESS.md`）

- [x] **Phase 0–2（已完成）**：DuckDB PIT 6 表仓库、本地异构 Parquet ETL、严格 PIT 对齐引擎、4 组行业脏点开关、三大物理现报模板、滚动 Huber 校准、3 股垂直切片实测与 29 项自动化测试。
- [ ] **Phase 3（下一阶段）**：接入国内日频期货/氧化铝/电价/锂/TC-RC 数据源；将产品映射泛化至申万有色（205 只）及全上游周期（煤炭/钢铁/基础化工，950 只）；构造 `Implied SUE`、`Unpriced Nowcast Gap`，完成财报季事件驱动（PEAD）、大样本横截面分层回测及 4 组消融实验 + `MIDAS-Ridge` 对照组。
- [ ] **Phase 4**：牛市/震荡/熊市三阶段归因、典型成功与失败个股深度复盘、生成机构级 PDF 研究报告。
