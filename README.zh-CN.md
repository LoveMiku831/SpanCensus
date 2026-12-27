# SpanCensus

[English](README.md) · [使用指南](docs/guide.zh-CN.md) · [下载 v0.7.0](https://github.com/LoveMiku831/SpanCensus/releases/tag/v0.7.0) · [版本说明](docs/releases/v0.7.0.md#简体中文)

**只问了一次，为什么用了这么多 Token？** SpanCensus 在本地分析 Codex、Claude Code 会话、请求日志或调用链。你能看到模型反复读了哪些内容、工具是否又执行了一次，以及哪些用量被重复上报。点击结论就能定位到对应调用。

![合成示例中，8 次调用共输入 17,000 个 Token，约 3,023 个来自重复发送的工具结果。](docs/summary.zh-CN.png)

## 跟着示例查一次

一次代码搜索只执行了一遍，但同一份搜索结果又被发给模型 **7 次**。每次约 267 个 Token，单这一项就贡献了约 **1,869 个重复输入 Token**。值得先检查的是，后面几次调用还需要全文吗？

手机上直接点开下面的问题即可查看证据。三个示例都使用合成数据。

<details>
<summary><b>第 4 次调用里的 701 个重复输入 Token 来自哪里？</b></summary>

这次调用带上了三份旧结果。搜索结果约 267 个 Token，源文件约 220 个，测试输出约 214 个，合计约 701 个。这些已经包含在该次调用的 2,750 个输入 Token 中。实际能省多少费用还取决于缓存和后续调用。

![第 4 次调用中，三份旧结果贡献了约 267、220 和 214 个 Token](docs/call-4.zh-CN.png)

在[离线示例](https://github.com/LoveMiku831/SpanCensus/releases/download/v0.7.0/replay-0.7.0.html)中点击「第 4 次调用」，再选择 `search_code`，高亮色块会标出这份结果在哪个请求中出现。

</details>

<details>
<summary><b>工具真的被反复执行了吗？</b></summary>

另一份记录里，智能体连续三轮读取文件、搜索内容，每轮参数和结果都相同。可以先检查搜索无结果时是否应该停止。日志能确认循环发生过，但无法单独算出循环的用量。

[查看用量解读](docs/overview.zh-CN.png) · [下载工具循环报告](https://github.com/LoveMiku831/SpanCensus/releases/download/v0.7.0/demo-0.7.0.html)

</details>

<details>
<summary><b>为什么上报了 21,300 个 Token，最后只计入 6,600 个？</b></summary>

同一笔调用被多处记录。扣除重复上报的 14,700 个 Token，剩下 6,600 个。与基线的 6,000 个相比，多出来的 600 个全部来自 `gateway.chat` 的输入。纠正统计本身不会减少账单。

[查看调用链](docs/report.zh-CN.png) · [下载用量对比报告](https://github.com/LoveMiku831/SpanCensus/releases/download/v0.7.0/baseline-0.7.0.html)

</details>

## 本地体验

需要 Python 3.11 或更高版本。无需模型密钥或服务器，默认只依赖 Python 标准库。

```sh
python -m pip install --upgrade https://github.com/LoveMiku831/SpanCensus/releases/download/v0.7.0/spancensus-0.7.0-py3-none-any.whl
python -m spancensus --demo
```

用浏览器打开 `spancensus-demo.html`。「用量解读」先解释数字和排查建议，「详细报告」提供调用链、筛选和核对依据。顶部可切换中英文。

## 分析自己的会话

只有显式指定 `--latest` 时才会搜索会话目录。它跨项目选取最近修改的一份会话，可能选中仍在进行的任务。要分析指定任务，请直接传入文件路径。

在本仓库根目录首次使用时，先创建已被 Git 忽略的 `local/` 目录，再任选一条分析命令。在其他项目中，请把报告保存到仓库以外的私人目录。

```sh
mkdir local
spancensus --latest codex --html local/codex.html
spancensus --latest claude --html local/claude.html
spancensus path/to/session.jsonl --html local/report.html
```

会话日志通常只能推算旧内容保留了多久。完整请求可以核对哪些结果确实再次发给了模型。报告会标明估算值。判断用量是否偏高时，可以用 `--baseline` 对比工作量相近的任务。

**要分享结论？** 打开「摘要卡片」，预览后复制文字或保存 PNG。卡片会略去名称、消息和 ID。用量数字本身也可能敏感，请先核对。完整 HTML、JSON 和日志请妥善保管。

## 深入使用

[工具采集与 CI 用量限制](docs/guide.zh-CN.md) · [核对规则](docs/accounting.md) · [真实数据验证](docs/validation.md) · [参与维护](CONTRIBUTING.md) · [MIT 许可证](LICENSE)
