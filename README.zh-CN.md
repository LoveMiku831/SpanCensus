# SpanCensus

**明明只搜了一次，为什么模型看了八遍？** 在这个编程示例里，智能体只搜索了一次代码，后面又把结果发给模型 7 次。SpanCensus 帮你分清，哪些旧结果反复占用输入，哪些工具真的执行了多次，哪些用量只是被重复记录。

**[打开交互演示，无需安装](https://lovemiku831.github.io/SpanCensus/?lang=zh)** · [English](README.md) · [本地体验](#本地体验) · [开发指南](docs/guide.zh-CN.md) · [v0.8.0](https://github.com/LoveMiku831/SpanCensus/releases/tag/v0.8.0)

[![合成示例中，8 次调用共输入 17,000 个 Token，约 3,023 个来自重复发送的工具结果。点击进入交互报告。](docs/summary.zh-CN.png)](https://lovemiku831.github.io/SpanCensus/?lang=zh)

## 动手试一次

在[搜索示例](https://lovemiku831.github.io/SpanCensus/?lang=zh)中，重复输入共约 **3,023** 个 Token，其中 **1,869** 个来自同一份搜索结果。首次保留全文，拖动滑块，把后续每份副本缩到 **128** 个 Token。

如果调用次数不变，预计能少输入 **973** 个 Token。展开计算说明，看看缓存如何影响判断。点「查看出现位置」，就能追溯每次带入这份结果的请求。

| 想查什么 | 在线体验 | 下载后离线查看 |
|---|---|---|
| 第 4 次调用带了哪些旧结果？ | [追溯 701 个重复输入 Token](https://lovemiku831.github.io/SpanCensus/?lang=zh) | [重复输入](https://github.com/LoveMiku831/SpanCensus/releases/download/v0.8.0/replay-0.8.0.html) |
| 智能体是不是在原地打转？ | [定位连续重复三轮的操作](https://lovemiku831.github.io/SpanCensus/loop.html?lang=zh) | [工具循环](https://github.com/LoveMiku831/SpanCensus/releases/download/v0.8.0/demo-0.8.0.html) |
| 为什么上报 21,300 个，实际计入 6,600 个？ | [查看重复上报的记录](https://lovemiku831.github.io/SpanCensus/baseline.html?lang=zh) | [用量对比](https://github.com/LoveMiku831/SpanCensus/releases/download/v0.8.0/baseline-0.8.0.html) |

三个示例都使用合成数据。无需登录、提供模型密钥或上传日志。

## 本地体验

需要 Python 3.11 或更高版本。命令行默认只依赖标准库。

```sh
python -m pip install --upgrade https://github.com/LoveMiku831/SpanCensus/releases/download/v0.8.0/spancensus-0.8.0-py3-none-any.whl
python -m spancensus --demo
```

用浏览器打开 `spancensus-demo.html`。如果只想看试算结果，运行 `python -m spancensus --demo --what-if 128`，无需生成文件。

## 分析自己的会话

请在仓库以外的私人目录中任选一条命令。要分析指定任务，直接传入日志路径。只有 `--latest` 会跨项目查找最近修改的会话，可能选中尚未结束的任务。

```sh
python -m spancensus path/to/session.jsonl --html report.html
python -m spancensus --latest codex --html report-codex.html
python -m spancensus --latest claude --html report-claude.html
```

Codex 和 Claude Code 会话日志可以**推算**旧结果保留了多久。完整请求和实时采集可以核实哪些文本确实再次出现。使用 OTLP 调用链可以核对重复上报的用量。

**想分享结论？** 打开「摘要卡片」预览文字或 PNG。卡片略去名称、消息和 ID，数字本身也可能敏感。请妥善保管完整报告、导出文件和日志。

## 参与贡献

[新手任务](https://github.com/LoveMiku831/SpanCensus/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22good%20first%20issue%22%20no%3Aassignee%20-label%3Aclaimed%20-label%3Amaintainer) · [全部可认领任务](https://github.com/LoveMiku831/SpanCensus/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22help%20wanted%22%20no%3Aassignee%20-label%3Aclaimed%20-label%3Amaintainer) · [报告问题或提问](https://github.com/LoveMiku831/SpanCensus/issues/new/choose)

先看任务留言，再单独回复 `我来认领`，可保留 7 天。[中文贡献指南](CONTRIBUTING.zh-CN.md)介绍了如何开始、验证和提交改动。公开示例请只用虚构数据。

## 开发者入口

[实时提醒与任务效果对比](docs/guide.zh-CN.md#试算缩短一份结果) · [计量规则](docs/accounting.md) · [真实数据验证](docs/validation.md) · [参与维护](CONTRIBUTING.zh-CN.md) · [MIT](LICENSE)

了解 [v0.9.0 路线图草案](ROADMAP.md)和[实验方案](docs/research.md)，或查看[版本记录](CHANGELOG.md)。想追溯某项结论的代码与测试，可从[架构说明](docs/architecture.md)和[协作规则](AGENTS.md)开始。
