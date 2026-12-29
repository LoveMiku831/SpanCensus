# 参与 SpanCensus

[English](CONTRIBUTING.md) · [新手任务](https://github.com/LoveMiku831/SpanCensus/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22good%20first%20issue%22%20no%3Aassignee%20-label%3Aclaimed%20-label%3Amaintainer) · [全部可认领任务](https://github.com/LoveMiku831/SpanCensus/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22help%20wanted%22%20no%3Aassignee%20-label%3Aclaimed%20-label%3Amaintainer) · [反馈问题](https://github.com/LoveMiku831/SpanCensus/issues/new/choose)

中英文都可以。用 Python 3.11 或更高版本在源码根目录运行 `python -m spancensus --demo --what-if 128`，无需模型密钥。复现问题、解释一个数字、完善文档，都能帮助其他用户。

## 认领和提交

1. 从 `help wanted` 里选任务，先看负责人、最近留言和关联 PR。`good first issue` 适合首次贡献，`agent-ready` 表示已给出文件范围和验收步骤。
2. 新发一条只含 `我来认领` 或 `I'd like to take this` 的评论。首条有效认领从留言时起保留 **7 天**。维护者稍后会登记负责人和 `claimed` 标签。如果多人认领，先等确认再动手。
3. 需要更多时间时，新发一条以 `进展：` 或 `Progress: ` 开头的具体进度说明，从该次更新起再保留 7 天。可先提交关联的草稿 PR。等待审核期间保留认领。若不再继续，请在原任务下说明。
4. Fork 仓库，从 `main` 新建分支。每个 PR 聚焦一项改动，目标分支选原仓库的 `main`。完整解决时在描述写 `Fixes #123`，部分工作用 `Refs #123`，并说明如何验证。欢迎使用 AI 辅助，提交前请逐项检查、测试并确保自己能解释改动。

## 安全反馈

通过[问题表单](https://github.com/LoveMiku831/SpanCensus/issues/new/choose)提交最小**虚构**示例、版本、命令、实际结果和手算的预期结果。不要公开真实会话、提示词、工具输出、私有名称、标识符、路径、密钥或完整报告。提交前检查代码差异和截图。[安全漏洞请私下报告](https://github.com/LoveMiku831/SpanCensus/security/advisories/new)。

## 在本地验证

在虚拟环境安装开发依赖，先运行任务中列出的检查，再执行完整测试。

```sh
python -m pip install -e ".[otel,dev,tokenizer,httpx]"
ruff format --check spancensus tests examples scripts
ruff check spancensus tests examples scripts
python -m unittest discover -s tests -v
python -m spancensus examples/agent.jsonl --baseline examples/baseline.json --names --html report.html --max-growth 600
```

- **报告**　离线打开生成的文件，切换语言和屏幕宽度，进入详细报告，检查重叠记录、调用跳转、折叠和导出。导出数字应和终端一致。安装 Playwright 和 Chromium 或 Chrome 后，运行 `python -m scripts.check_report`。仅更换私有名称，摘要文字和 PNG 应保持不变。
- **重复输入**　运行 `python -m spancensus examples/requests.jsonl --names --html report-replay.html --max-replay 3023`。默认计量方式下限额改成 3022 应失败。验证滑块的两个端点和请求跳转，区分直接观测与推算，报告不得嵌入原始请求正文。
- **计量**　提供一个应去重和一个应保留的例子，打乱记录顺序后结论应一致。每条记录的计入、重叠、待确认三部分之和应等于原始数量。无法确认身份时保留为不同调用。在[计量指南](docs/accounting.md)写清字段含义、包含关系和新增规则。
- **兼容性**　核心命令行保持零运行时依赖。公开选项或行为有变化时，同步更新两份 README、[英文指南](docs/guide.md)和[中文指南](docs/guide.zh-CN.md)。内置演示需与 `examples/requests.jsonl` 一致。

## 维护者如何协作

- 即使暂时无人认领，`help wanted` 也优先留给社区。维护者可用 `maintainer` 单开设计、发布和紧急修复任务并分配给自己。遇到不可避免的重叠，先说明原因并协调范围。
- [每日巡检](https://github.com/LoveMiku831/SpanCensus/actions/workflows/community.yml)计划在北京时间 09:17 运行，汇总开放 PR、草稿和待核实的认领。它只读，不会发帖、分配、合并或释放任务。可在本地运行 `python -I -S scripts/community.py` 查看公开队列。
- 核对首条有效认领，设置负责人并加 `claimed`。引用、事后编辑或机器人留言不计。7 天没有进展时，先人工检查评论、关联工作和草稿。确认释放后，由仓库所有者单独回复 `Open for claims`，清除负责人和 `claimed`，保留 `help wanted` 供重新认领。
- 对照验收标准审核改动、隐私、CI 结果和未解决的反馈，指出具体问题。等待审核时继续保留认领。**大范围重构须在动工前得到仓库所有者批准。**
- 主分支、PR 和每周一北京时间 11:17 的 CI 覆盖 Python 3.11–3.14。若上游变化引起失败，先重跑，再用虚构数据复现。修改适配器前查看[录制数据验证](docs/validation.md)，保留原有验证依据。不要提交录制数据或生成的报告。打标签前在源码目录外测试安装包。
