# 合成演练任务卡：非线性热弛豫数值方法验算

本样例为离线演练用合成算例（非正式评测用例，不代表原作者运行或物理实验）。

## 核验要求

1. 盘点 `paper_notes.md`、`repo_config.json`、`tolerances.json` 与 `candidates/` 下两份数值积分脚本，记录实际文件哈希并显式登记缺失的原始热电偶实验数据与上游代码仓库。
2. 三列核对全部关键参数（论文声明 / 仓库默认 / 实际运行），标出 `dt` 等来源不一致项，并对论文未声明的参数记 `not_reported`。
3. 实际运行两份候选方法脚本并采集真实运行环境与运行日志。
4. 严格按 `tolerances.json` 事前容差比较 `T_final`、`integrated_energy`、`half_life_t`、`initial_decay_rate` 及 `thermocouple_lab_rmse`，对超差指标结合源码与日志进行归因，不可比指标诚实说明原因。
