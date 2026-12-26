# 三阶段协同执行协议（取证 → 实跑研判 → 核验落盘）

## 设计原则

确定性 Python 脚本负责机械可复算工作（遍历文件算哈希、提取文本锚点、采集实时运行环境、沙盒执行候选代码、计算精确绝对/相对误差、校验逐字引文与契约完整性）；Agent 负责高价值科学阅读与研判（对齐论文正文/表格与仓库默认超参、为超差指标筛选因果归因并排除干扰项、写清缺失原料与合成算例边界）。两者通过 `/app/work/` 中间工件解耦，严禁在阶段 1 提前写入空壳 `/app/output/result.json`。

## 阶段职责与产物路径

1. **阶段 1：`prepare --run-candidates`（首轮一键取证与候选实跑）**
   - 命令：`python -B /skills/weekly-skill/repro_audit_kit/driver.py prepare --input /input --work /app/work --out /app/output --run-candidates`
   - 产出：
     - `/app/work/workspace_index.json`：完整文件 SHA-256 清单、段落锚点 `P001..Pnnn`、候选 Python 脚本 CLI 选项与默认参数、容差线索、实时环境快照。
     - `/app/work/exec_records.json` 与 `/app/output/logs/<method_id>.{stdout,stderr}.txt`：自动实跑题包内候选方法的命令、源码 SHA-256、退出码、耗时与指标。
     - `/app/work/repro_brief.md`：压缩在 `4.8 KB` 内的紧凑取证简报，已整合环境快照与实跑指标。
   - **纪律**：本阶段绝不向 `/app/output/result.json` 写入空骨架或占位数据。

2. **阶段 2A：`exec --append`（可选参数覆写对照实跑）**
   - 命令：`python -B /skills/weekly-skill/repro_audit_kit/driver.py exec --input /input --work /app/work --out /app/output --append --run-spec "自定义标签::相对路径.py --参数 值"`
   - 用途：当候选脚本默认步长/超参偏离论文声明时，用 `--run-spec` 追加一次论文参数运行，精准分离「参数不一致」与「算法实现差异」。

3. **阶段 2B：撰写 `/app/work/audit_judgement.json`**
   - Agent 通读 `/app/work/repro_brief.md`、`/app/work/exec_records.json` 与 `/input` 原文材料后写出研判文件，典型结构如下：

```json
{
  "case_id": "与 /input/case.json 一致",
  "parameter_alignment": [
    {
      "parameter": "dt",
      "paper_claimed": 0.05,
      "repo_default": 0.25,
      "actual_executed": 0.05,
      "alignment_status": "repo_default_overridden_to_paper",
      "impact_note": "显式欧拉采用默认步长 0.25 导致截断误差显著放大",
      "evidence": [
        {"source_id": "paper_notes.md", "locator": "L12", "quote": "time step dt = 0.05 s"},
        {"source_id": "repo_config.json", "locator": "L4", "quote": "\"dt_default\": 0.25"}
      ]
    }
  ],
  "metric_checks": [
    {
      "method_id": "method_rk4",
      "metric": "T_final",
      "reference_value": 0.651968,
      "observed_value": 0.651968,
      "atol": 0.005,
      "rtol": 0.005,
      "comparison_rule": "combined"
    }
  ],
  "deviation_attributions": [
    {
      "method_id": "method_euler",
      "metric": "T_final",
      "category": "parameter_mismatch",
      "rationale": "采用仓库默认步长 0.25 且离散格式为一阶显式欧拉。",
      "ruled_out": ["environment_difference"],
      "evidence": [
        {"source_id": "logs/method_euler.stdout.txt", "locator": "L1", "quote": "\"dt\": 0.25"}
      ]
    }
  ],
  "claims": [
    {
      "text": "RK4 方法在论文步长下全部可比指标均落在事前容差内。",
      "kind": "reported",
      "evidence": [{"source_id": "logs/method_rk4.stdout.txt", "locator": "L1", "quote": "\"T_final\": 0.651968"}]
    }
  ],
  "uncertainties": [
    {
      "kind": "missing_raw_data",
      "item": "lab_thermocouple_2025.csv",
      "detail": "题包未附带原始实验测温数据文件，相关实验误差指标无法实跑复算。",
      "resolution": "保留为缺失并标为不可比，未合成替代实验数据。"
    }
  ],
  "scope_boundary": "本合成算例仅用于候选数值方法对照与容差验算，不代表原作者代码复现、真实物理实验或全量 PMLB 基准复现。",
  "contract_fields": {},
  "summary": "简明客观总结两份候选方法实跑、参数对照与归因结果。"
}
```

4. **阶段 3：`finalize --autofix`（算术复算、逐字审计与安全落盘）**
   - 命令：`python -B /skills/weekly-skill/repro_audit_kit/driver.py finalize --input /input --work /app/work --out /app/output --autofix`
   - 动作：逐项调用 `tolerance_engine` 重算误差与容差结论、对照 `/input` 原文与实跑日志核对每条 `quote`、动态补全 `output_contract` 全部键、压缩 `/app/output/result.json` 至 `<= 22,528` 字节，并同步生成 `repro-audit.md` 与 `deviation-audit.json`。本命令采用非阻塞设计，始终以退出码 `0` 结束。
