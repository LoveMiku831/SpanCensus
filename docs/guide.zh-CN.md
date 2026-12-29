# SpanCensus 使用指南

[快速开始](../README.zh-CN.md) · [English](guide.md) · [核对规则](accounting.md) · [真实数据验证](validation.md)

## 从用量找到具体操作

新生成的 HTML 默认打开**用量解读**。首屏说明输入和输出各占多少、建议先查哪一步，并标明哪些数字来自推算。没有提供同类任务作对比时，单次用量只能说明分布。点击「怎么看这些数字」可查看术语解释。

- 点击建议按钮或排行榜中的一行，进入**详细报告**，定位到具体调用、工具结果、重复上报或待核记录。排行榜按整份报告汇总，各列出最多五项。
- 在调用详情中，点击一份重复输入的结果，可回到复用矩阵，查看它出现在哪些请求中。点击顶部「用量解读」即可返回。
- 也可直接进入「详细报告」查看完整调用链、核对依据、工具行为与长度模拟。两种视图使用同一份数据。导出 JSON 包含整次分析。

![用量解读建议检查连续执行三轮的两个步骤](overview.zh-CN.png)

点击「摘要卡片」预览数字，再选择复制文字或保存 1200 × 630 的 PNG。即使指定了 `--names`，摘要也不会包含工具名、路径、ID 或对话内容。数字本身仍可能敏感，分享前请检查。总量待核实时不提供摘要卡片。「导出 JSON」会保留完整核对数据，请妥善保管。

一次调用可能带有许多旧结果。详情默认列出最大的五份，可展开其余来源，逐项查看估算值，定位结果出现在哪次请求中。

## 试算缩短一份结果

[打开滑块演示](https://lovemiku831.github.io/SpanCensus/?lang=zh)，或任选下面一条命令。两条命令都不会生成报告文件。

```sh
python -m spancensus --demo --what-if 128
python -m spancensus --demo --what-if 128 --json
```

首页选出重复输入总量最高的一份结果。首次保留全文，后续每次只保留指定长度。示例里，假设其他条件不变，7 × (267 − 128) = **少输入 973 个 Token**。其中原来未命中缓存的部分约为 139 到 973 个。点击「查看出现位置」追溯具体请求。「详细报告」里的滑块则会调整所选调用链中的所有结果。

![单份结果试算和展开的缓存说明](what-if.zh-CN.png)

指定 `--what-if N` 后，JSON 才会增加 `what_if` 字段。Python 中可直接调用 `plan_replay(report, keep=N)`。使用数据前先检查 `available`，无法试算时查看 `reason`。需要完整请求或已结束的实时采集。只有会话日志、用量待核实、归属不明确或文本不完整时，不提供数值预测。试算不会修改请求或改变预算检查结果，摘要卡片仍展示原始统计。

### 实时提醒

```python
from spancensus import LiveTracker, ReplayBudget

budget = ReplayBudget(10, on_exceed=print)
with LiveTracker(on_event=budget) as tracker:
    for _ in range(2):
        body = {"messages": [{"role": "tool", "tool_call_id": "t", "content": "x" * 48}]}
        ticket = tracker.request(body)
        tracker.finish(ticket, {"input_tokens": 100, "output_tokens": 5})
```

第二次请求带入旧结果，累计重复输入约 12 个 Token，触发一次提醒。每段会话单独创建预算对象。实际接入时，在发送前将完整请求体传给 `request`，拿到最终用量后调用 `finish`。首次超过限额时，同步回调只提供请求序号、累计重复量、限额和内容是否完整的标记。调用方负责处理回调异常。预算提醒不会编辑或取消请求。`budget.partial` 为真时，有部分内容无法计量。要做严格检查，请对完整采集使用 `--max-replay`。

### 验证任务效果

用调整前后的两种方案重跑相同任务，保持模型、工具、验收条件和初始输入一致。每次运行生成一份 JSONL，每行记录一个任务的匿名编号、由独立验收得出的通过情况和实际输入输出量。

下面是两组虚构结果，用来说明仅看整体通过率是不够的。在源码仓库根目录（Python 3.11 或更高版本，无需可选依赖）创建已被 Git 忽略的 `local/` 目录：

```sh
mkdir -p local
```

将以下两行保存为 `local/before.jsonl`：

```json
{"case":"parse-01","passed":true,"input":120,"output":30}
{"case":"parse-02","passed":false,"input":80,"output":20}
```

将以下两行保存为 `local/after.jsonl`：

```json
{"case":"parse-01","passed":false,"input":75,"output":15}
{"case":"parse-02","passed":true,"input":70,"output":20}
```

运行对比，再将基线与自身对比作为对照。在 POSIX shell 中，`echo $?` 会打印上一条命令的退出码。

```sh
python -m examples.compare_runs local/before.jsonl local/after.jsonl
echo $?
python -m examples.compare_runs local/before.jsonl local/before.jsonl
echo $?
```

| 预期结果 | 调整前与调整后 | 调整前与自身 |
|---|---:|---:|
| 通过率 | 50% → 50% | 50% → 50% |
| 输入 Token | 200 → 145 | 200 → 200 |
| 输出 Token | 50 → 35 | 50 → 50 |
| Token 总量 | 250 → 180 | 250 → 250 |
| Token 差额 | -70 | 0 |
| 退步任务数 | 1 | 0 |
| 恢复通过任务数 | 1 | 0 |
| 退出码 | 1 | 0 |

调整后的方案少用了 70 个 Token，但 `parse-01` 由通过变为失败，`parse-02` 恢复通过。即使整体通过率不变，由于存在退步任务，对比仍返回退出码 1。同一文件与自身对比时，两个任务的通过情况都没有变化，因此返回 0。数据无效或两边任务不一致时返回 2。上线前逐项复查退步任务，费用另看实际计费和缓存记录。

## 安装或升级到 v0.8.0

使用 Python 3.11 或更高版本。命令行默认只依赖标准库。将 `session.jsonl` 替换为本地日志或导出文件的路径。

```sh
python -m pip install --upgrade https://github.com/LoveMiku831/SpanCensus/releases/download/v0.8.0/spancensus-0.8.0-py3-none-any.whl
python -m spancensus session.jsonl --html report.html
```

用浏览器打开 `report.html`。已有的 HTML 文件会保留生成时的界面。升级后，请使用原始输入文件重新生成报告。若要运行下方的完整示例，可获取 [v0.8.0 源码](https://github.com/LoveMiku831/SpanCensus/tree/v0.8.0)。

```sh
git clone --branch v0.8.0 --depth 1 https://github.com/LoveMiku831/SpanCensus.git
cd SpanCensus
```

## 运行调用循环示例

在仓库根目录执行以下命令。每次采集都需要一个新文件名。

```sh
python -m examples.live live.jsonl
python -m spancensus live.jsonl --html report.html
python -m spancensus live.jsonl --fail-on loop --fail-on repeated-empty-search
```

示例交替执行三轮 Read 和 Grep，最后一条命令按预期返回 1。点击「定位循环」会选中这段操作，点击编号查看具体调用。在「工具调用行为」中切回「全部」，可以查看 1 个循环、2 次重复读取和 3 次明确零命中。单次零命中可能符合预期，只有主动选择的规则才影响门禁。

[40 条公开轨迹](validation.md#tool-behavior)中，18 对间隔后重读和 11 次零命中均与独立核对一致。中间可能发生状态变化的重读只提示复查。可按需启用 `--fail-on repeated-read`、`empty-search`、`repeated-empty-search`、`search-streak` 或 `loop`。详见[判断条件和覆盖范围](accounting.md#tool-behavior)。

## 实时跟踪工具结果，正文不落盘

打开上面的报告可以逐步查看结果何时生成、首次进入请求、重复出现、被改写、消失和重新出现。工具完成时传入名称、参数和结果即可同步检测。

```python
from spancensus import LiveTracker

with LiveTracker("capture.jsonl") as live:
    live.produced("call-1", "原文", name="Read", arguments={"file_path": "notes.txt"})
    ticket = live.request({"messages": [
        {"role": "tool", "tool_call_id": "call-1", "content": "摘要"}
    ]})
    live.finish(ticket, {"input_tokens": 50, "output_tokens": 6})
```

每条会话使用独立实例，传入实际发送的完整请求和最终用量。`LiveTracker(on_event=callback)` 支持只通过回调消费事件，`produced` 事件的 `alerts` 字段会立即给出命中规则。并行工具请传 `parallel=True`，任务切换时调用 `live.boundary()`。日志仅保留本地编号、分类、相对时间、大小、状态、检测结果和用量等元数据，仍需妥善保管。详见 [HTTPX 钩子和采集边界](accounting.md#live-capture)及 [8 个真实请求的离线验证](validation.md#live-transport-replay)。

## 查看工具结果的重复输入

```sh
python -m spancensus examples/requests.jsonl --names --html report-replay.html
```

用浏览器打开报告。默认估算下，17,000 个输入 Token 中约有 3,023 个来自重复发送的工具结果。选择「第 4 次调用」，可以看到其中约 701 个重复输入 Token 来自三份旧结果，分别为 267、220 和 214 个。点击 `search_code` 可定位到矩阵中的对应色块。

绿色代表首次进入请求，紫色表示同一工具 ID 的相同文本再次出现。点击色块可以检查对应调用。拖动滑块，模拟在调用过程不变时限制工具结果长度能减少多少重复输入。

完整请求快照可直接核对文本。Codex、Claude Code 会话通常只有事件顺序，只能推算结果保留到压缩、输入缩短或其他可识别的重置边界。OTLP 元数据导出器不记录工具正文，仅用于核对用量。

默认按每个文本块的 UTF-8 字节数除以 4 向上取整。若要用另一种分词方式核对同一示例，请运行以下命令。首次使用分词器需联网下载公开词表，正文在本地处理。

```sh
python -m pip install ".[tokenizer]"
python -m spancensus examples/requests.jsonl --names --tokenizer o200k_base --max-replay 3631 --html report-replay.html
```

合成示例中，324 token 的搜索结果又进入了 7 次请求，贡献 2,268 个重复输入 token。重复量已经包含在输入总数里。缓存命中率和后续行为会影响最终费用。

`--max-replay` 支持完整请求快照和覆盖完整的实时采集记录。出现推算、缺失或不支持的内容时，检查会失败。比较时请固定分词器。Python 可用 `audit(load_requests(records))` 在内存中分析请求，无须落盘原文。详见[数据格式](accounting.md#observed-content)。

## 核对重复上报

![示例展示 SDK 和网关记录了同一笔调用](report.zh-CN.png)

```sh
python -m spancensus examples/agent.jsonl --baseline examples/baseline.json --names --html report.html
```

打开报告，点击「展开变化明细」查看输入、输出和调用次数的变化。也可在「用量解读」的重复上报列表中选择 `sdk.chat`，再点击详情里的 `gateway.chat`，查看这笔用量最终计入了哪个节点。

| 同一份合成代码审查任务 | 基线 | 本次 | 差额 |
|---|---:|---:|---:|
| 全部上报记录直接求和 | 6,000 | 21,300 | +15,300 |
| 父级汇总 | 0 | 9,600 | +9,600 |
| 多层记录同一响应 | 0 | 3,000 | +3,000 |
| 日志重复投递 | 0 | 2,100 | +2,100 |
| **计入的模型用量** | **6,000** | **6,600** | **+600** |

新增的 600 token 全在 `gateway.chat` 的输入里。其余 14,700 token 是这份样本中重复统计的部分。纠正统计不会直接减少供应商账单。

## 直接分析 Codex 和 Claude Code 日志

只有显式使用 `--latest` 才会搜索会话目录。在本仓库根目录首次使用时，先创建已被 Git 忽略的 `local/` 目录，再选择一个工具。在其他项目中，请选用版本控制范围以外的私人目录。

```sh
mkdir local
spancensus --latest codex --html local/codex.html
spancensus --latest claude --html local/claude.html
```

程序跨项目检查文件元数据，选中最近修改的会话。该会话可能仍在进行。

- Codex 默认在 `~/.codex/sessions` 下递归查找 `rollout-*.jsonl`，可用 `CODEX_HOME` 指定根目录。
- Claude Code 默认在 `~/.claude/projects` 下的各项目目录中查找 JSONL，可用 `CLAUDE_CONFIG_DIR` 指定根目录。程序跳过 `agent-*` 文件和嵌套的子代理日志。

搜索会跳过目录树内的符号链接和 Windows 重解析点。多份日志修改时间并列最新时，请直接指定文件路径。程序只打开选中的一份会话，解析失败时不会改读其他日志。显式指定 `--baseline` 时会额外读取基线文件。

完整报告和 JSON 导出需妥善保管。即使隐藏名称，用量、时间和操作规律仍可能暴露任务特征。Git 忽略规则仅适用于本仓库未被跟踪的文件。已纳入版本控制或保存在其他仓库中的报告不受保护。

```sh
python -m spancensus examples/codex.jsonl --names --html local/codex-example.html
python -m spancensus examples/claude.jsonl --strict --json
```

将示例路径替换为 `~/.codex/sessions` 或 `~/.claude/projects` 下的单份 JSONL。默认自动识别，也可以用 `--format codex`、`--format claude` 或 `--format otlp` 限制格式。会话原始 ID 会替换为文件内序号。只在可信日志上使用 `--names` 显示模型及工具名称。

Codex 优先使用逐次响应记录。Claude Code 按消息 ID 合并分片，把未缓存输入、缓存读取和写入相加。发现流式汇总和逐次记录不符时，报告会显示差额并阻止严格检查通过。详见[实测结果和复现方法](validation.md)。

## 接自己的数据

在仓库根目录安装命令行，读取已有 OTLP JSON 导出、逐行 JSON 批次或简化节点列表。文件名换成 `-` 可以从标准输入读取。

```sh
python -m pip install .
spancensus traces.json --html report.html
spancensus traces.jsonl --json > audit.json
spancensus candidate.json --baseline previous.json --max-growth 500 --max-overlap 0
```

- `--baseline` 对比两个文件的完整用量，请选择工作量相当的任务。默认按操作类型归组，`--names` 会进一步按节点名称分组。
- `--format auto` 自动识别输入，也可显式指定 `otlp`、`codex`、`claude`、`requests` 或 `live`。
- `--fail-on 规则名` 在检测到选定的行为时返回失败，例如 `loop` 或 `repeated-empty-search`。可以重复指定多条规则。
- `--html 文件名` 生成可离线打开的双语报告，`--json` 向标准输出写入完整核对数据。
- `--max-tokens` 限制本次计入总量，`--max-overlap` 限制重复量，`--max-growth` 限制比基线多出的 token 数。等于上限时通过。
- `--strict` 遇到待复核项或没有可计入调用时阻止通过。指定任意上限都会同时启用此检查，基线也在检查范围内。
- 退出码 `0` 表示报告生成成功且指定检查通过，`1` 表示检查未通过，`2` 表示参数、数据或读写错误。未指定检查时，待复核项会保留在报告中。

## 给 Python Agent 增加导出插件

以下命令通过真实 OpenTelemetry SDK 生成合成调用，无须 API 密钥。重复运行会向同一文件追加新调用链。

```sh
python -m pip install ".[otel]"
python -m examples.record
spancensus local/sdk.jsonl --html report-sdk.html
```

实际集成时，将导出器挂到现有的 `TracerProvider` 上，用现有埋点记录模型用量。

```python
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from spancensus.otel import CensusExporter

provider.add_span_processor(BatchSpanProcessor(CensusExporter("run.jsonl")))
# 在此运行已接入追踪的任务。任务完成后，先刷新再读取文件。
provider.force_flush()
```

每个进程、每次待比较的运行应使用独立文件。插件只保留追踪标识、父子关系、时间、识别出的操作类型、用量字段和用于关联响应的摘要。默认舍弃节点原名、提示词、工具参数、返回正文和原始响应 ID。若要查看原名，导出时需设置 `names=True`，分析时再加 `--names`。标识符和时间仍可能关联具体业务，请谨慎分享。

## 适用边界

报告只反映导出文件中的记录。采样丢失、未上报的重试、供应商计价和缺少可比较的响应标识都会影响解释。缓存读写和推理用量按上报规范作为明细呈现，不能再加一次。详见[核对规则与限制](accounting.md)。

项目遵循 [MIT 许可证](../LICENSE)。欢迎提交[使用合成数据复现的问题](https://github.com/LoveMiku831/SpanCensus/issues)，请勿上传生产调用链。
