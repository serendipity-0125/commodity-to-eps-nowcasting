"""Same execution and cost assumptions across all variants, native coverage."""

from threadpoolctl import threadpool_limits
from src.backtest.cross_sectional import command, report, run

if __name__ == "__main__":
    with command() as c, threadpool_limits(limits=1):
        report(run(c, ablation=True), "ablation_summary")
