// Only aggregate numbers and translated constants may enter the card.
// Report labels, span IDs, file paths and gate messages stay in the report.
function cardFact() {
  if (b) {
    return [
      signed(d.counted),
      tr("Change in counted tokens", "计入用量的变化"),
      tr(
        `From ${fmt(b.counted)} to ${fmt(s.counted)} tokens`,
        `从 ${fmt(b.counted)} 变为 ${fmt(s.counted)} 个 Token`,
      ),
    ];
  }
  if (s.overlap) {
    return [
      fmt(s.overlap),
      tr("Duplicate tokens excluded", "已扣除的重复上报量"),
      tr(
        `${fmt(s.raw)} reported, ${fmt(s.counted)} counted`,
        `上报 ${fmt(s.raw)}，核对后计入 ${fmt(s.counted)} 个 Token`,
      ),
      s.overlap / s.raw,
      [s.raw, tr("reported", "上报总量")],
    ];
  }
  const pattern = ranked.pattern?.f;
  if (pattern?.kind === "loop") {
    return [
      tr(`${fmt(pattern.cycles)} rounds`, `${fmt(pattern.cycles)} 轮`),
      tr(
        pattern.period === 1
          ? "The same step repeated"
          : `The same ${fmt(pattern.period)} steps repeated`,
        `相同的 ${fmt(pattern.period)} 个步骤连续执行`,
      ),
      tr("The cost of this loop is unknown", "无法单独核算循环的用量"),
    ];
  }
  if (highlightRepeat) {
    return [
      pct(measure.repeat_tokens, s.input),
      tr(
        observed ? "of input came from reused tool results" : "of input may come from earlier results",
        observed ? "的输入来自重复发送的工具结果" : "的输入可能来自重复发送的工具结果",
      ),
      tr(
        `${observed ? "Estimated" : "Inferred"} · ${fmt(measure.repeat_tokens)} of ${fmt(s.input)} input tokens`,
        `${observed ? "估算" : "按会话推算"} · ${fmt(measure.repeat_tokens)} / ${fmt(s.input)} 个输入 Token`,
      ),
      measure.repeat_tokens / s.input,
      [measure.repeat_tokens, tr("repeat tokens", "重复输入 Token")],
    ];
  }
  const input = s.input >= s.output;
  const amount = input ? s.input : s.output;
  if (!s.counted)
    return ["0", tr("Counted tokens", "计入的 Token"), tr("Recorded calls only", "仅统计已记录的调用")];
  return [
    pct(amount, s.counted),
    tr(
      input ? "Share of usage from input" : "Share of usage from output",
      input ? "输入占总用量的比例" : "输出占总用量的比例",
    ),
    tr("Based on counted calls", "根据已计入的调用计算"),
    amount / s.counted,
    [s.counted, tr("total tokens", "计入总量")],
  ];
}

function drawCard(ctx, fact, stats, badge) {
  const [value, label, detail, share] = fact;
  const white = "#ffffff",
    muted = "#c3cbe4",
    mint = "#73efd0";
  function text(str, x, y, size, weight, color, width, align = "left") {
    ctx.textAlign = align;
    ctx.fillStyle = color;
    ctx.font = `${weight} ${size}px "Segoe UI", Arial, "PingFang SC", "Microsoft YaHei", sans-serif`;
    ctx.fillText(str, x, y, width);
  }
  ctx.fillStyle = "#191f3c";
  ctx.fillRect(0, 0, 1200, 630);
  // SpanCensus mark, drawn locally so the exported PNG has no external assets.
  ctx.fillStyle = "#7958ed";
  ctx.beginPath();
  ctx.roundRect(56, 44, 58, 58, 16);
  ctx.fill();
  ctx.lineCap = "round";
  ctx.lineWidth = 6;
  ctx.strokeStyle = white;
  ctx.beginPath();
  for (const [x, y, len] of [
    [72, 60, 27],
    [72, 73, 16],
    [81, 86, 18],
  ]) {
    ctx.moveTo(x, y);
    ctx.lineTo(x + len, y);
  }
  ctx.stroke();
  ctx.fillStyle = mint;
  ctx.beginPath();
  ctx.arc(98, 73, 4, 0, 2 * Math.PI);
  ctx.fill();
  text("SpanCensus", 132, 86, 40, 700, white, 380);
  text(
    share == null ? badge : badge + " · " + stat(s.calls, "call", "calls", "次调用"),
    1140,
    83,
    30,
    500,
    muted,
    590,
    "right",
  );
  text(value, 52, 265, 142, 700, mint, 730);
  text(label, 58, 343, 43, 650, white, 742);
  text(detail, 58, 404, 33, 450, muted, 758);
  const ring = (radius, part, color, weight) => {
    ctx.strokeStyle = color;
    ctx.lineWidth = weight;
    ctx.beginPath();
    ctx.arc(990, 280, radius, -Math.PI / 2, Math.PI * (2 * part - 0.5));
    ctx.stroke();
  };
  ctx.lineCap = "butt";
  ring(125, 1, "#53517f", 26);
  if (share != null) ring(125, share, mint, 26);
  else ring(125, 1, "#a698f8", 26);
  ring(146, 1, "#4a4971", 2);
  const [count, unit] = fact[4] || [
    s.calls,
    tr(s.calls === 1 ? "model call" : "model calls", "次模型调用"),
  ];
  text(fmt(count), 990, 289, 64, 700, white, 196, "center");
  text(unit, 990, 333, 26, 500, muted, 192, "center");
  ctx.fillStyle = "#4c5275";
  ctx.fillRect(60, 465, 1080, 2);
  stats.forEach(([title, n], i) => {
    const x = 60 + i * 377;
    text(title, x, 523, 29, 500, muted, 330);
    text(fmt(n), x, 588, 53, 700, white, 333);
  });
}

function showCard() {
  const dialog = $("summaryCard"),
    text = $("cardText"),
    image = $("cardPreview");
  const fact = cardFact();
  const badge = demo ? tr("Synthetic example", "合成示例") : tr("Token usage", "Token 用量分析");
  const stats = [
    [tr("Input", "输入"), s.input],
    [tr("Output", "输出"), s.output],
    [tr("Total tokens", "计入总量"), s.counted],
  ];
  $("cardTitle").textContent = tr("Summary card", "摘要卡片");
  $("dismissCard").ariaLabel = tr("Close", "关闭");
  $("cardPrivacy").textContent = tr(
    "Includes usage figures only. Review before sharing. Names, IDs and messages are omitted.",
    "只包含用量数字和解读，已略去名称、ID 和消息内容。分享前请核对数字。",
  );
  text.setAttribute("aria-label", tr("Summary text", "摘要文字"));
  text.value = [
    "SpanCensus · " + badge,
    (highlightRepeat && !b ? fact[0] + tr(" ", "") + fact[1] : fact[0] + " · " + fact[1]) +
      " · " +
      fact[2],
    [stat(s.calls, "call", "calls", "次调用"), ...stats.map(([label, n]) => label + " " + fmt(n))].join(
      " · ",
    ),
  ].join("\n");
  $("cardStatus").textContent = "";
  $("copyCard").textContent = tr("Copy text", "复制文字");
  $("saveCard").textContent = tr("Save PNG", "保存 PNG");
  $("copyCard").onclick = async () => {
    try {
      await navigator.clipboard.writeText(text.value);
      $("cardStatus").textContent = tr("Copied", "已复制");
    } catch {
      text.focus();
      text.select();
      $("cardStatus").textContent = tr(
        "Text selected. Use your device’s Copy action.",
        "文字已选中，请使用设备的复制功能。",
      );
    }
  };
  try {
    drawCard(image.getContext("2d"), fact, stats, badge);
    image.hidden = $("saveCard").hidden = false;
  } catch {
    image.hidden = $("saveCard").hidden = true;
    $("cardStatus").textContent = tr(
      "Image unavailable. You can still copy the text.",
      "此浏览器无法生成图片，可复制文字。",
    );
  }
  $("saveCard").onclick = () => {
    const link = document.createElement("a");
    link.download = "spancensus-summary.png";
    link.href = image.toDataURL("image/png");
    link.click();
  };
  $("dismissCard").onclick = () => dialog.close();
  dialog.showModal();
}
