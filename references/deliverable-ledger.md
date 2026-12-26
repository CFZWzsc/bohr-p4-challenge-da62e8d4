# 真实落盘产物清单与可复算台账规范

## `/app/output/` 标准交付矩阵

每次完整执行完成后，`/app/output/` 目录必须落地以下可独立核验的文本产物（并在 `result.json.verification.artifacts` 中登记精确字节数与 SHA-256）：

| 落盘路径 | 格式 | 核心职责 |
| :--- | :--- | :--- |
| `/app/output/result.json` | JSON（`<= 22,528 B`） | 契约齐全的结构化主结果，承载全部 `output_contract` 键、`case_id`、`status`、参数对照、容差判定、归因与证据 |
| `/app/output/repro-audit.md` | Markdown | 人类可读完整复核报告：实测环境快照、参数三列对照表、两份候选方法实跑表、容差误差明细表、偏差归因、不确定性与逐字证据索引 |
| `/app/output/deviation-audit.json` | JSON | 机器可读差异与异常台账：参数不一致子集、全部 `exceeds_tolerance` 与 `uncomparable_*` 指标、归因审计与逐字引文命中率 |
| `/app/output/logs/<method_id>.stdout.txt` | UTF-8 文本 | 各候选数值方法实跑的完整标准输出（已脱敏宿主机路径） |
| `/app/output/logs/<method_id>.stderr.txt` | UTF-8 文本 | 各候选数值方法实跑的完整标准错误输出（用于区分依赖缺失、报错崩溃与数值偏差） |

若 `/input/case.json` 的 `output_contract` 额外声明了路径型文件（`{"type": "path", "value": "<rel_path>"}`），`contract_finalizer` 会确保 `/app/output/<rel_path>` 真实存在且非空。

## 独立重跑与可复算要素（Reproducibility Checklist）

为确保第三方评审无需猜测即可重算并核查每一项数字，交付产物必须闭环保留五类溯源要素：

1. **输入指纹**：所有读入论文、配置、容差表与候选脚本的相对路径、字节数与 SHA-256（见 `/app/work/workspace_index.json` 与 `method_runs[].script_sha256`）。
2. **环境快照**：实际运行时的 Python 版本、操作系统与架构、CPU 核数、IEEE-754 `float_info`、关键线程/随机性环境变量（`PYTHONHASHSEED`、`OMP_NUM_THREADS` 等）及科学计算库实测版本。
3. **执行命令与遥测**：逐项保留精确命令行（沙盒虚拟路径）、退出码、墙钟耗时与日志相对路径。
4. **事前容差与算术公式**：明确记录每项指标的 `atol`、`rtol` 与 `comparison_rule`，以及由脚本直接算出的 `signed_diff`、`abs_error`、`rel_error` 和 `margin_ratio`。
5. **跨文件一致性核对**：交付前核查 `result.json` 与 `repro-audit.md` / `deviation-audit.json` 中的候选方法数量、退出码、通过/超差计数与缺失项列表完全一致，无前后矛盾。

## 工作区卫生纪律

- 中间过程文件（`workspace_index.json`、`repro_brief.md`、`exec_records.json`、`audit_judgement.json`、`runs/`）统一置于 `/app/work/`，避免污染 `/app/output/`。
- 全程使用 `python -B` 与 `PYTHONDONTWRITEBYTECODE=1`，不生成 `.pyc` 或 `__pycache__`。
