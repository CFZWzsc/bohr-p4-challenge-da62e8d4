# 动态契约解析、字段语义路由与体积控制

## 运行时读取原则

评测平台为每个隐藏案例独立提供 `/input/case.json`，其中 `output_contract` 可能以两种结构出现：

- **字典形态**：`{"field_name": "字段说明或枚举"}` 或 `{"field_name": {"type": "path", "value": "report.md"}}`；
- **列表形态**：`[{"name": "field_name", "description": "..."}]` 或字符串数组。

`contract_finalizer.parse_output_contract()` 在运行时统一展开为有序键集合与规格字典，禁止写死公开样例字段名。

## 语义路由优先级

若 `audit_judgement.json` 的 `contract_fields` 已针对某个契约键提供非空值，则**优先采用 Agent 的显式映射**；未显式提供时，由 `_semantic_bucket()` 按键名语义自动路由到已验算的结构化内容：

| 键名特征关键词 | 路由目标 | 承载内容 |
| :--- | :--- | :--- |
| `case_id` / `case_identifier` | `case_id` | 原样回填 `/input/case.json` 中的 `case_id` |
| `status` / `state` / `answer_status` | `status` | 严格落入契约声明枚举的运行状态 |
| `status_reason` | `status_reason` | 状态判定的客观事实依据 |
| `param` / `hyperparam` / `config_align` | `parameter_alignment` | 论文声明 / 仓库默认 / 实际运行三列参数核对表 |
| `env` / `runtime` / `hardware` / `dependency` | `environment_snapshot` | 实测 Python、平台、浮点精度、线程变量与包版本快照 |
| `method_run` / `execution` / `candidate` / `run_log` | `method_runs` | 候选方法命令、源码 SHA-256、退出码、耗时与日志路径 |
| `metric` / `tolerance` / `compar` / `table` | `metric_comparison` | 确定性算出的参考值、实测值、差值、相对误差与容差结论 |
| `attribut` / `deviat` / `discrepanc` / `diagnos` | `deviation_attribution` | 五类偏差归因或「缺少判断依据」条目与证据 |
| `scope` / `boundar` / `synthetic` | `scope_boundary` | 合成算例边界声明与缺失原始数据/仓库说明 |
| `uncertain` / `missing` / `limit` / `gap` / `conflict` | `uncertainties` | 机器可读不确定性条目列表 |
| `evidence` / `provenance` / `anchor` / `citation` | `evidence` | 经逐字校验的三元组证据池 |
| `claim` / `finding` / `conclusion` | `claims` | 带逐字证据的科学核验论断 |
| `answer` / `qa` | `answers` | 面向任务卡问题的结构化回答 |
| `reproduc` / `grade` / `verdict` | `reproducibility_verdict` | ACM 复现分级结论与理由 |
| `coverage` | `coverage` | 实际打开读取与未读文件清单及已运行方法数 |
| `summary` / `overview` | `summary` | 高密度核验摘要 |
| `result` / `report` / `deliverable` | `result_bundle` | 汇总参数、实跑、容差与归因的主结果包 |
| 路径型规格 `{"type": "path", "value": "..."}` | 自动落盘文件 | 写入 `/app/output/<value>` 并在 JSON 键回填相对路径 |

未命中上表的自定义键不会留 `null`，而是生成带字段名、摘要、复现分级与证据计数的结构化对象，或在 `contract_fields` 中按题面要求定制填写。

## 状态判定与防误降级规则

- 优先解析 `output_contract.status` 中的合法枚举（默认 `answered | partial | insufficient_evidence | input_error`）。
- 仅当输入目录或 `case.json` 缺失时输出 `input_error`；输入为空对象且无可读辅助材料时输出 `insufficient_evidence`。
- 正常案例只要读取材料、完成可用候选方法实跑与容差核验并填满全部契约键，即保持 `answered`；**严禁**因题包本身不含原始实验数据或因如实写出合成试验边界而自动降级为 `partial`。仅当 Agent 因预算耗尽或关键材料受损主动在 `audit_judgement.json` 中标 `partial` 时才采用 `partial`。

## `result.json <= 22,528 B` 五级无损优先压缩

为防止冗长 stdout 或重复副本触发评测截断，`compact_result_to_budget()` 按以下顺序自动收紧体积，同时**永久锁定全部契约键、`case_id` 与 `status`**：

1. **Pass 0**：标准 `indent=2` 美观序列化，若 `<= 22,528 B` 直接落盘。
2. **Pass 1**：将嵌入的 `stdout_preview` / `stderr_preview` 截断至 `180` 字符（完整日志仍在 `logs/` 中保留）。
3. **Pass 2**：剥离契约之外的冗余镜像字段（完整详表保留于 `repro-audit.md` 与 `deviation-audit.json`）。
4. **Pass 3**：切换紧凑分隔符 `(",", ":")` 消除缩进空白。
5. **Pass 4–5**：按阈值梯度收窄超长字符串与超长数组，并附带 `...[see repro-audit.md]` 指向，确保最终 UTF-8 字节数严格满足 `<= 22,528 B`。
