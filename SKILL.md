---
name: paper-numerical-repro-audit
description: 面向科研论文数值方法验算与差异归因场景；读取论文材料、题包内两份候选数值脚本与事前容差，执行实跑并采集环境快照、完成参数三列核对、算术容差判定及逐字证据溯源。
---

# 论文数值方法实跑验算与差异归因指南

## 触发范围与边界

- **适用情形**：题包给出论文正文/表格、两份候选数值脚本与事前容差，要求实跑程序、核对参数来源与实时环境、按容差量化误差并归因超差原因。
- **核心边界**：组织方合成算例仅用于方法对照与数值验算，不等同于原作者原始运行、真实物理实验或全量 PMLB 基准复现；缺失的原始数据集或外部仓库必须原样登记为缺失，绝不编造。

## 立即执行的 4 步闭环（第 1 轮直接开工，6–10 轮内闭环交付）

**高效原则**：不要通读 `repro_audit_kit/` 源码，不要编写临时探测脚本解析 `workspace_index.json` 或手算容差，也不要在命令后追加 `| tail` 等管道（脚本 stdout 已精简）；按以下 4 步直接推进：

```bash
# 第 1 步（Turn 1 直接执行）：盘点 /input 哈希、采集实测环境并自动实跑候选脚本（不预写空 result.json）
python -B /skills/weekly-skill/repro_audit_kit/driver.py prepare \
  --input /input --work /app/work --out /app/output --run-candidates
```

```bash
# 第 2 步（可选对照实验）：若需按论文参数覆写某候选脚本以分离参数与算法误差，追加运行：
python -B /skills/weekly-skill/repro_audit_kit/driver.py exec \
  --input /input --work /app/work --out /app/output --append \
  --run-spec "自定义标签::相对脚本路径.py --参数 值"
```

- **第 3 步（直接读取与研判）**：`/app/work/paragraph_anchors.md` 已附带全部文档与实跑日志的精确行号（`L1`, `L2`, ...），`/app/work/audit_judgement.template.json` 已给出 `finalize` 识别的完整键名模板；**禁止**翻阅 `contract_finalizer.py` 等引擎源码或自写临时脚本查行号。用 `read_file` 读完 `repro_brief.md`、`paragraph_anchors.md` 与 `audit_judgement.template.json` 后，立即用 `write_file` 写出 `/app/work/audit_judgement.json`（无需手算差值，只需填入 `reference_value`/`observed_value`/`atol`/`rtol`）。

```bash
# 第 4 步（确定性算术容差复算、逐字校验与 <=22KB 落盘，完成后校验并收尾）
python -B /skills/weekly-skill/repro_audit_kit/driver.py finalize \
  --input /input --work /app/work --out /app/output --autofix
```

## 动态契约与硬约束

1. 唯一结构权威为 `/input/case.json` 中的 `output_contract`；`/app/output/result.json` 必须原样保留 `case_id` 并覆盖全部契约键，禁止 `null` 或空占位。
2. 首轮不得预写空的 `/app/output/result.json`；最终 `result.json` 严格控制在 `22,528` 字节以内（详表与完整日志落盘到 `/app/output/repro-audit.md`、`deviation-audit.json` 与 `logs/`）。
3. 正常案例完成两份候选方法实跑、参数对照、容差核验与缺失项如实登记后，`status` 保持 `answered`，不得因题包本身缺失外部实验数据而误降级为 `partial`。
4. 预算为 64 请求、900 秒、每轮 16,384 tokens；严禁输出宿主机路径、密钥或自评措辞。

## `/app/work/audit_judgement.json` 结构要点

- `case_id`：与 `/input/case.json` 一致。
- `parameter_alignment`：三列核对列表，每项含 `parameter`、`paper_claimed`（论文未写填 `"not_reported"`）、`repo_default`、`actual_executed`、`alignment_status`（`aligned` / `param_source_mismatch` / `paper_not_reported` / `repo_default_overridden_to_paper`）及 `evidence`。
- `metric_checks`：交由脚本精确算出 `signed_diff`/`abs_error`/`rel_error`/`verdict`，每项含 `method_id`、`metric`、`reference_value`、`observed_value`（缺失填 `null`）、`atol`、`rtol`、`comparison_rule`（默认 `combined`）。
- `deviation_attributions`：每条超差指标必有 `method_id`、`metric`、`category`（五类：`parameter_mismatch` / `environment_difference` / `data_or_split_difference` / `implementation_difference` / `paper_underspecified`，缺据时必标 `insufficient_attribution_basis`）、`rationale`、`ruled_out` 与 `evidence`。
- `claims` / `answers` / `evidence`：证据必须为连续逐字三元组 `{source_id, locator, quote}`（≤300 字符），严禁改写原文。
- `uncertainties` / `scope_boundary` / `contract_fields` / `summary`：结构化登记缺失原始数据与仓库、显式声明合成试验边界，并在 `contract_fields` 填充自定义契约键。

## 验收检查与异常处理

- **找得齐 / 跑得对 / 对得上 / 讲得清**：输入与源码均留 SHA-256；环境用实测运行时值；误差用脚本容差判定，禁用「接近」代替；运行崩溃（`dependency_missing` / `execution_failed`）与数值超差严格区分。
- **扫描 PDF 或异常输入**：PDF 缺文本层自动标记 `pdf_no_text_layer`（不崩溃）；输入缺失或空壳时 `finalize --autofix` 恒以退出码 `0` 写出 `input_error` 或 `insufficient_evidence`。

## 渐进参考资料（按需单跳查阅）

| 参考文档 | 何时查阅 |
| :--- | :--- |
| `references/workflow-stages.md` | 需要查看 `audit_judgement.json` 完整 JSON 示例或三阶段数据流时 |
| `references/contract-mapping.md` | 遇到复杂/列表型 `output_contract`、路径型产物或 22 KB 压缩策略时 |
| `references/provenance-rules.md` | 需要核对逐字三元组规范、推断前提标注与合成试验边界红线时 |
| `references/deliverable-ledger.md` | 需要确认 `/app/output` 落盘清单与 SHA-256 可复算台账时 |
| `references/tolerance-and-fallback.md` | 需要查表确认容差公式、ACM 复现分级与异常退路时 |
