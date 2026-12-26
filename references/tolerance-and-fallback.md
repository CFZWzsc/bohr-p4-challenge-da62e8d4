# 容差算术标准、五类归因与失败退路手册

## 1. 事前容差精确算术规则（`tolerance_engine.py`）

严禁靠口算或直觉写「数值接近」；所有可比数值指标统一由脚本计算：

- **有符号差值**：$\Delta = x_{\text{obs}} - x_{\text{ref}}$
- **绝对误差**：$e_{\text{abs}} = |x_{\text{obs}} - x_{\text{ref}}|$
- **相对误差**：当 $|x_{\text{ref}}| > 0$ 时 $e_{\text{rel}} = e_{\text{abs}} / |x_{\text{ref}}|$；当 $x_{\text{ref}} = 0$ 且 $e_{\text{abs}} = 0$ 时记 `0.0`，否则记 `null`（避免零除错误）。
- **判定规则（`comparison_rule`）**：
  - `combined`（默认，对齐 IEEE / NumPy `isclose`）：$e_{\text{abs}} \le \text{atol} + \text{rtol} \cdot |x_{\text{ref}}|$
  - `abs_only`：$e_{\text{abs}} \le \text{atol}$
  - `rel_only`：$e_{\text{abs}} \le \text{rtol} \cdot |x_{\text{ref}}|$
  - `strict_both`（与门）：同时满足绝对与相对容差
  - `either`（或门）：满足绝对或相对容差之一
- **不可比显式枚举**：缺论文参考值记 `uncomparable_missing_reference`；缺实测值（如运行崩溃或原始实验数据缺失）记 `uncomparable_missing_observed`；未声明任何容差记 `uncomparable_no_tolerance`。

## 2. 参数三列对齐判定（论文声明 / 仓库默认 / 实际运行）

| 情形 | `alignment_status` | 处理规范 |
| :--- | :--- | :--- |
| 三列一致 | `aligned` | 附论文与配置出处 |
| 仓库默认与论文冲突，但实跑已按论文覆写 | `repo_default_overridden_to_paper` | 记录覆写命令与对比效果 |
| 仓库默认与论文冲突，且实跑沿用了仓库默认 | `param_source_mismatch` | 列为高优先级超差归因候选 |
| 论文未声明，仅仓库给出默认值 | `paper_not_reported` | 论文列写 `not_reported`，严禁把默认值冒充论文声明 |
| 仓库未给默认值，按论文参数设定 | `repo_not_reported` | 仓库列写 `not_reported` |

## 3. 超差五类归因与「缺少判断依据」门槛

每条 `exceeds_tolerance` 指标必须归入以下六个受控类别之一：

1. `parameter_mismatch`：超参数/步长/收敛阈值/随机种子未按论文设定。
2. `environment_difference`：Python、数值库、BLAS/硬件精度或并行线程差异导致可验证漂移。
3. `data_or_split_difference`：样本子集、预处理、切分方式或合成替代数据与论文不同。
4. `implementation_difference`：算法离散阶次、更新公式、边界条件或后处理实现与论文描述不同。
5. `paper_underspecified`：论文关键细节缺失或正文与附录自相矛盾导致无法唯一复原。
6. `insufficient_attribution_basis`（**缺少判断依据**）：在已有材料和日志下无法证实具体主因时必须选用此项，同时在 `ruled_out` 列出已排除的因素，严禁凭空猜测。

**硬性门禁**：前五类归因若未附带有效 `evidence` 引文，`validate_attributions()` 会自动将其 `explainable` 置为 `false` 并降为 `insufficient_attribution_basis`。

## 4. ACM 风格复现分级

- `reproducible_within_tolerance`：可执行方法成功运行、全部可比指标均落在事前容差内且无缺失关键材料阻塞。
- `partially_reproducible`：部分候选方法或指标通过容差，另一部分超差或存在缺失原始数据/不可比指标。
- `not_reproducible`：全部候选方法运行失败或全部可比指标超差。
- `insufficient_materials`：缺少可执行代码或可比指标。

## 5. 常见失败模式与安全退路

| 异常情形 | 正确处置 |
| :--- | :--- |
| 候选脚本因缺依赖或运行时异常退出（`rc != 0`） | 如实记 `dependency_missing` / `execution_failed` 及 stderr 原文；绝不将程序崩溃误判为数值超差 |
| 候选脚本超时 | 记 `run_status="timeout"` 并保留截断前日志 |
| PDF 为扫描件无文本层 | `material_scanner` 自动回退多后端后记 `pdf_no_text_layer`，不抛异常崩溃 |
| 原始数据集或原作者仓库缺失 | 写入 `uncertainties` 与 `scope_boundary`，相关指标记 `uncomparable_missing_observed`，不合成假数据 |
| 输入目录不存在或 `case.json` 为 `{}` | `finalize --autofix` 安全写出 `input_error` / `insufficient_evidence` 且退出码保持 `0` |
| 模型请求预算逼近上限 | 立即落盘已有实跑与研判成果，若关键步骤未完成则显式标 `partial` 并注明人工接管点 |
