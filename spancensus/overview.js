// Both views use the audit payload. The overview spans the entire run. Every
// link carries its trace index because different traces can reuse local IDs.
Object.assign(icons, {
  card: '<rect x="3" y="4" width="18" height="16" rx="3"/><path d="M7 15v-3m5 3V8m5 7v-5"/>',
  overview:
    '<rect x="3" y="3" width="7" height="7" rx="1.4"/><rect x="14" y="3" width="7" height="7" rx="1.4"/><rect x="3" y="14" width="7" height="7" rx="1.4"/><rect x="14" y="14" width="7" height="7" rx="1.4"/>',
  ledger: '<path d="M9 5h12M9 12h12M9 19h12"/><path d="M3 5h1M3 12h1M3 19h1" stroke-width="3"/>',
  arrow: '<path d="M4 12h16m-6-6 6 6-6 6"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 7v.4"/>',
  aim: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/><path d="M1 12h3M20 12h3M12 1v3M12 20v3"/>',
  echo: '<path d="m16 2 4 4-4 4M4 11V9a3 3 0 0 1 3-3h13M8 22l-4-4 4-4m12-1v2a3 3 0 0 1-3 3H4"/>',
  chart: '<path d="M4 20v-6M10 20V5M16 20v-9M22 20V3" stroke-width="3"/>',
});

const replay = r.replay,
  measure = replay?.summary,
  observed = replay?.mode === "observed";
const canSplitInput =
  measure &&
  s.input >= measure.first_tokens + measure.repeat_tokens &&
  !s.pending &&
  !s.review &&
  !s.overlap;
const incomplete =
  measure && (measure.excluded_calls || measure.partial_results || measure.unsupported_results);
const pct = (n, total) => {
  if (!total) return "—";
  const value = (100 * n) / total;
  if (value > 0 && value < 0.1) return "<0.1%";
  if (n < total && value >= 99.95) return ">99.9%";
  return Number(value.toFixed(1)) + "%";
};
const movement = (n) => (n ? (n > 0 ? "增加 " : "减少 ") + fmt(Math.abs(n)) : "不变");
const showTrace = (i) => (r.traces.length > 1 ? tr("Trace ", "链 ") + (i + 1) + " · " : "");
const localId = (x) => "#" + parseInt(x.tool, 16) + (x.version ? ".v" + x.version : "");
const labelFor = (x) =>
  x.name && x.name !== "execute_tool" ? esc(x.name) : tr("Tool result", "工具结果");
const historyAt = (i) => replay?.traces[r.traces[i].id];

function rankEvidence() {
  const calls = [],
    repeats = [],
    overlaps = [],
    reviews = [];
  let loop, repeated, miss, streak;
  r.traces.forEach((t, i) => {
    const history = historyAt(i);
    const requests = new Map(history?.requests.map((q) => [q.span, q.number]));
    for (const x of t.spans) {
      const entry = { i, x, number: requests.get(x.id) };
      if (x.decision === "counted") calls.push(entry);
      if (x.overlap) overlaps.push(entry);
      if (x.issues.length) reviews.push(entry);
    }
    history?.results.forEach((x, index) => {
      if (x.repeat_tokens) repeats.push({ i, x, index });
    });
    for (const f of r.detection?.traces[t.id]?.findings || []) {
      if (f.kind === "loop" && (!loop || f.length > loop.f.length)) loop = { i, f };
      if (f.kind === "search_streak" && (!streak || f.length > streak.f.length)) streak = { i, f };
      if (f.kind === "repeated_read") repeated ??= { i, f };
      if (f.kind === "empty_search" && f.previous) miss ??= { i, f };
    }
  });
  function top(rows, key) {
    return rows.sort((a, b) => b.x[key] - a.x[key]).slice(0, 5);
  }
  return {
    calls: top(calls, "counted"),
    repeats: top(repeats, "repeat_tokens"),
    overlaps: top(overlaps, "overlap"),
    reviews: top(reviews, "pending"),
    pattern: loop || streak || repeated || miss,
  };
}
const ranked = rankEvidence();
const provisional = !s.calls || s.review || b?.review || (b && !b.calls);
const highlightRepeat =
  canSplitInput &&
  !incomplete &&
  !ranked.pattern &&
  s.input >= s.output &&
  ranked.repeats[0]?.x.repeat_calls > 1;

function updateTabs() {
  document.title = tr("Token usage", "Token 用量分析") + " · SpanCensus";
  $("views").ariaLabel = tr("Report view", "报告视图");
  $("briefBtn").innerHTML = icon("overview") + tr("Overview", "用量解读");
  $("fullBtn").innerHTML = icon("ledger") + tr("Detailed report", "详细报告");
}
function reveal(node) {
  node.tabIndex = -1;
  node.focus({ preventScroll: true });
  node.scrollIntoView({ block: "start" });
}
let returnButton,
  returnY = 0;
function openView(full) {
  if (full && !$("brief").hidden) {
    returnY = scrollY;
    returnButton = $("brief").contains(document.activeElement) ? document.activeElement : null;
  }
  $("brief").hidden = full;
  $("full").hidden = !full;
  $("briefBtn").setAttribute("aria-pressed", !full);
  $("fullBtn").setAttribute("aria-pressed", full);
  window.scrollTo(0, full ? 0 : returnY);
  if (!full && returnButton?.isConnected) returnButton.focus({ preventScroll: true });
}
$("briefBtn").onclick = () => openView(false);
$("fullBtn").onclick = () => {
  openView(true);
  // Do not construct thousands of table rows until the detailed view is requested.
  if (!selected) reset();
};

function inspect(target) {
  openView(true);
  if (target === "overview" || target.group) {
    if (!selected) reset();
    if (target.group) {
      const box = $("overview").querySelector(".groups");
      box.open = true;
      box.querySelector(".located")?.classList.remove("located");
      const row = box.querySelector('[data-group="' + r.changes.indexOf(target.group) + '"]');
      row.classList.add("located");
      reveal(row);
    }
    return;
  }
  traceIndex = target.i;
  if (target.f) {
    reset({ id: target.f.tool });
    const panel = $("behavior");
    panel.querySelector('[data-rule="' + target.f.kind + '"]').click();
    const row = panel.querySelector('[data-finding="' + target.f.tool + '"]');
    row.classList.add("located");
    row.scrollIntoView({ block: "center" });
    reveal(panel);
  } else if (target.index !== undefined) {
    const first = target.inCall || target.x.ranges[0][0];
    const width = pageWidth();
    reset({ start: Math.floor((first - 1) / width) * width, id: target.x.tool });
    const row = $("replay").querySelector('[data-result="' + target.index + '"]');
    row.classList.add("located");
    row.scrollIntoView({ block: "center" });
    const ranges = target.x.ranges.map(([a, b]) => (a === b ? a : a + "–" + b)).join(", ");
    if (target.inCall) {
      const cell = row.querySelectorAll("[data-req]")[target.inCall - 1 - pageStart];
      cell?.classList.add("currentCell");
    }
    const evidence = document.createElement("div");
    evidence.className = "found";
    const name = labelFor(target.x);
    evidence.innerHTML = `<b>${name} · ${tr("Result ID ", "结果编号 ")}${localId(target.x)}</b>　${
      observed ? tr("In calls ", "出现于第 ") : tr("Inferred in calls ", "推算出现于第 ")
    }${ranges}${tr(". ", " 次调用。")}${fmt(target.x.tokens)} × ${fmt(target.x.repeat_calls)} ${tr(
      target.x.repeat_calls === 1 ? "repeat" : "repeats",
      "次重复",
    )} ≈ ${fmt(target.x.repeat_tokens)} Token${tr(
      ". Select a cell to inspect a call.",
      "。点选色块查看该次调用。",
    )}`;
    $("replay").querySelector(".rpgrid").before(evidence);
    reveal($("replay"));
  } else {
    reset({ id: target.x.id, filter: target.filter });
    showSelection();
  }
}

function scope() {
  const source =
    {
      requests: tr("Request snapshots", "请求快照"),
      live: tr("Live capture", "实时采集记录"),
      codex: tr("Codex transcript", "Codex 会话日志"),
      claude: tr("Claude Code transcript", "Claude Code 会话日志"),
    }[r.session?.source] || tr("Trace export", "调用链导出记录");
  return [
    demo ? tr("Synthetic example", "合成示例") : source,
    stat(s.calls, "call", "calls", "次调用"),
    ...(r.traces.length > 1 ? [stat(r.traces.length, "trace", "traces", "条调用链")] : []),
  ].join("　·　");
}

// Keep accounting corrections and estimated tool text on separate denominators.
function takeaway() {
  if (!s.calls)
    return [
      tr("No model usage can be confirmed", "目前无法确认模型用了多少 Token"),
      tr(
        "This file has no model calls with both input and output counts. A zero here does not mean the task was free.",
        "文件里没有可核对输入和输出用量的模型调用。缺少记录时，不能把用量当成零。",
      ),
    ];
  const io = tr(
    `The model read ${fmt(s.input)} tokens and generated ${fmt(s.output)}. `,
    `模型共读入 ${fmt(s.input)} 个 Token，生成 ${fmt(s.output)} 个。`,
  );
  if (s.review || b?.review || (b && !b.calls))
    return [
      tr("Check the records before comparing usage", "先核对记录，再判断用量"),
      io +
        tr(
          "These figures include only counted calls. Some records need review.",
          "这里只汇总了已计入的调用，仍有记录需要复核。",
        ),
    ];
  if (b) {
    const change =
      d.counted === 0
        ? tr("Counted usage is unchanged", "核对后，两次用量相同")
        : tr(
            `Counted usage ${d.counted > 0 ? "rose" : "fell"} by ${fmt(Math.abs(d.counted))} tokens`,
            `核对后，用量${d.counted > 0 ? "增加" : "减少"}了 ${fmt(Math.abs(d.counted))} 个 Token`,
          );
    const compare = tr(
      `Counted usage went from ${fmt(b.counted)} to ${fmt(s.counted)}. `,
      `计入用量从 ${fmt(b.counted)} 变为 ${fmt(s.counted)}。`,
    );
    const raw = tr(
      `This run reported ${fmt(s.raw)} tokens, including ${fmt(s.overlap)} counted more than once. `,
      `本次记录相加是 ${fmt(s.raw)}，其中 ${fmt(s.overlap)} 来自重复上报。`,
    );
    return [
      change,
      (s.overlap ? raw : "") +
        compare +
        tr(
          `Input ${signed(d.input)}, output ${signed(d.output)}.`,
          `输入${movement(d.input)}，输出${movement(d.output)}。`,
        ),
    ];
  }
  if (s.overlap)
    return [
      tr(
        `${fmt(s.overlap)} tokens were reported more than once`,
        `有 ${fmt(s.overlap)} 个 Token 被重复上报`,
      ),
      tr(
        `The records add up to ${fmt(s.raw)}. Counting each call once leaves ${fmt(s.counted)}. `,
        `记录直接相加是 ${fmt(s.raw)}，每次调用只计一次后为 ${fmt(s.counted)}。`,
      ) + io,
    ];
  if (!s.counted) return [tr("Recorded calls show zero tokens", "已记录的调用用量为零"), io];
  if (highlightRepeat && observed) {
    const share = pct(measure.repeat_tokens, s.input);
    return [
      tr(
        `Reused tool results made up about ${share} of input`,
        `约 ${share} 的输入是重复发送的结果`,
      ),
      tr(
        `Of ${fmt(s.input)} input tokens, about ${fmt(measure.repeat_tokens)} came from tool results sent again. The model generated ${fmt(s.output)} tokens.`,
        `输入共 ${fmt(s.input)} 个 Token，其中约 ${fmt(measure.repeat_tokens)} 个来自反复发送的工具结果。模型生成了 ${fmt(s.output)} 个 Token。`,
      ),
    ];
  }
  const input = s.input >= s.output;
  const share = pct(input ? s.input : s.output, s.counted);
  const title = input
    ? tr(`Input accounts for ${share} of usage`, `${share} 的用量来自模型读入的内容`)
    : tr(`Output accounts for ${share} of usage`, `${share} 的用量来自模型生成的内容`);
  let note = "";
  if (canSplitInput && !incomplete && measure.repeat_tokens) {
    const value = fmt(measure.repeat_tokens),
      part = pct(measure.repeat_tokens, s.input);
    const intro = observed
      ? tr("About", "输入中约有")
      : tr("The transcript suggests about", "按会话顺序推算，输入中约有");
    note = tr(
      `${intro} ${value} tokens (${part} of input) came from repeated tool results.`,
      `${intro} ${value} 个 Token 来自重复发送的工具结果，占输入的 ${part}。`,
    );
  } else if (s.calls > 1) {
    note = tr(
      `That averages ${fmt(Math.round(s.counted / s.calls))} tokens per call.`,
      `平均每次调用约用 ${fmt(Math.round(s.counted / s.calls))} 个 Token。`,
    );
  }
  return [title, io + note];
}

function recommend() {
  // Pick one place to investigate. Missing evidence takes precedence over growth,
  // then duplicate records, repeated operations, repeated text and individual calls.
  const { reviews, pattern, repeats, overlaps, calls } = ranked;
  if (reviews.length) {
    const item = reviews[0];
    return [
      tr(
        `${fmt(s.review)} ${s.review === 1 ? "record needs" : "records need"} review`,
        `有 ${fmt(s.review)} 条用量记录需要复核`,
      ),
      esc(explain(item.x.issues[0])),
      tr("Check record", "定位待核记录"),
      { ...item, filter: "review" },
    ];
  }
  if (b?.review || (b && !b.calls))
    return [
      tr("Check the reference run", "请先检查对比任务"),
      tr(
        "The reference has unresolved or missing usage. A difference could come from incomplete data.",
        "对比任务的记录不完整或有待复核项。用量差异可能来自数据缺失。",
      ),
      tr("See comparison", "查看对比"),
      "overview",
    ];
  if (b && r.changes.length) {
    // A decrease may outweigh an increase. Choose a group moving in the net direction.
    const group = r.changes.find((c) => c.delta.counted * d.counted > 0) || r.changes[0];
    const v = group.delta;
    if (r.changes.length === 1 && v.input > 0 && !v.output && !v.calls) {
      return [
        tr(
          `The entire increase came from input to ${esc(group.name)}`,
          `新增用量全部来自 ${esc(group.name)} 的输入`,
        ),
        tr(
          `Input rose from ${fmt(group.before.input)} to ${fmt(group.after.input)}. Call count and output stayed the same. Check what was added to the input.`,
          `调用次数和输出量都没变。输入从 ${fmt(group.before.input)} 增至 ${fmt(group.after.input)} 个 Token，先检查多传了哪些内容。`,
        ),
        tr("Compare calls", "展开变化明细"),
        { group },
      ];
    }
    const label = tr(
      `${esc(group.name)} changed by ${signed(v.counted)} tokens`,
      `${esc(group.name)} 的用量变化为 ${signed(v.counted)} 个 Token`,
    );
    const detail = tr(
      `Changes in input ${signed(v.input)}, output ${signed(v.output)}, calls ${signed(v.calls)}. `,
      `输入${movement(v.input)}，输出${movement(v.output)}，调用次数${movement(v.calls)}。`,
    );
    return [
      label,
      detail +
        (s.overlap
          ? tr(
              "Correcting duplicate records affects reporting only. Check what changed in this group.",
              "重复上报只影响统计。请核查这组调用的变化。",
            )
          : tr("Compare similar tasks to interpret this change.", "请确认两次任务的工作量是否相近。")),
      tr("Compare calls", "展开变化明细"),
      { group },
    ];
  }
  if (overlaps.length)
    return [
      tr("Check where the same usage was recorded twice", "检查同一笔用量在哪里被重复记录"),
      tr(
        "The extra records have already been removed from the total. Removing them at the source only changes reporting.",
        "总用量已经扣除了重复记录。修正上报方式能让统计更准确，无法直接减少费用。",
      ),
      tr("Find duplicate", "定位重复上报"),
      { ...overlaps[0], filter: "overlap" },
    ];
  if (pattern) {
    const f = pattern.f;
    if (f.kind === "loop")
      return [
        tr(
          `${f.period === 1 ? "One step" : "The same " + f.period + " steps"} ran ${f.cycles} times`,
          `相同的 ${f.period} 个步骤连续执行了 ${f.cycles} 轮`,
        ),
        tr(
          "The arguments and results stayed the same. Check when the task should stop or try another approach. The token cost of this loop is unknown.",
          "每一轮的参数和结果都一样。先检查任务何时应该停止或换一种做法。现有记录无法单独算出这段循环用了多少 Token。",
        ),
        tr("Find the loop", "定位循环"),
        pattern,
      ];
    if (f.kind === "search_streak")
      return [
        tr(`${f.length} searches in a row found nothing`, `连续 ${f.length} 次搜索都没有结果`),
        tr(
          "Check whether the search scope or keywords should change.",
          "先确认搜索范围和关键词是否合适。",
        ),
        tr("Inspect searches", "定位搜索步骤"),
        pattern,
      ];
    const read = f.kind === "repeated_read";
    return [
      read
        ? tr("The same read returned identical content", "再次读取时拿到了相同内容")
        : tr("The same search found nothing again", "同样的搜索再次没有结果"),
      read
        ? tr(
            "Check whether the second read still needed fresh data.",
            "确认第二次读取时，能否直接沿用上次的结果。",
          )
        : tr(
            "Check the search scope and any filters.",
            "检查搜索范围和筛选条件，确认是否需要再次搜索。",
          ),
      tr("Inspect steps", "查看相关步骤"),
      pattern,
    ];
  }
  if (highlightRepeat) {
    const item = repeats[0],
      x = item.x,
      name = labelFor(x),
      n = fmt(x.repeat_calls);
    const share = pct(x.repeat_tokens, measure.repeat_tokens);
    const totalShare = pct(x.repeat_tokens, s.input);
    return [
      observed
        ? tr(`One tool result was sent ${n} more times`, `同一份结果又发送了 ${n} 次`)
        : tr(
            `One result may have stayed in ${n} later requests`,
            `同一份结果可能被后续 ${n} 次请求沿用`,
          ),
      tr(
        `${name} ${localId(x)} contributed about ${fmt(x.repeat_tokens)} tokens (${share} of repeats, ${totalShare} of input). Could later calls use a summary?`,
        `${name} ${localId(x)} 约用了 ${fmt(x.repeat_tokens)} 个 Token，占重复输入的 ${share}、全部输入的 ${totalShare}。检查后续调用能否只用摘要。`,
      ),
      tr("Find this result", "定位这份结果"),
      item,
    ];
  }
  if (calls.length && s.counted) {
    const item = calls[0],
      x = item.x;
    const label =
      showTrace(item.i) +
      (item.number ? tr("Call ", "第 ") + item.number + tr("", " 次调用") : esc(x.name));
    return [
      tr(`${label} used ${fmt(x.counted)} tokens`, `${label} 用了 ${fmt(x.counted)} 个 Token`),
      tr(
        `This call accounts for ${pct(x.counted, s.counted)} of counted usage. `,
        `这次调用占已计入用量的 ${pct(x.counted, s.counted)}。`,
      ) +
        (x.input >= x.output
          ? tr(
              "Check which earlier messages or tool results were still needed.",
              "先检查这一步还需要哪些历史消息和工具结果。",
            )
          : tr(
              "Check whether the task needed this much output.",
              "先检查这一步是否需要生成这么多内容。",
            )),
      tr("Inspect call", "定位这次调用"),
      item,
    ];
  }
  return [
    tr("Check recorded usage", "核对本次用量"),
    tr("Check the input and output counters.", "请检查输入和输出的记录。"),
    tr("Show details", "查看详情"),
    "overview",
  ];
}

function usageBuckets() {
  return canSplitInput && !incomplete && (measure.first_tokens || measure.repeat_tokens)
    ? [
        [
          "other",
          tr("Other input", "其余输入"),
          s.input - measure.first_tokens - measure.repeat_tokens,
        ],
        ["fresh", tr("First tool input", "首次发送的工具结果"), measure.first_tokens],
        ["repeated", tr("Repeated tool input", "重复发送的工具结果"), measure.repeat_tokens],
        ["generated", tr("Model output", "模型输出"), s.output],
      ]
    : [
        ["other", tr("Model input", "模型输入"), s.input],
        ["generated", tr("Model output", "模型输出"), s.output],
      ];
}
function composition() {
  const buckets = usageBuckets();
  let start = 0;
  const arcs = buckets.map(([key, , amount]) => {
    if (!amount) return "";
    const share = (100 * amount) / s.counted;
    const gap = share === 100 ? 0 : Math.min(0.42, share / 4);
    const circle = `<circle class="${key}" cx="60" cy="60" r="52" pathLength="100"
      stroke-dasharray="${share - gap} ${100 - share + gap}" stroke-dashoffset="${-start}"/>`;
    start += share;
    return circle;
  });
  return `<div class="mix"><div class="ring">
    <svg viewBox="0 0 120 120" aria-hidden="true" fill="none" stroke-width="11">
      <circle cx="60" cy="60" r="52" stroke="#edf0f6"/>${arcs.join("")}
    </svg>
    <strong style="font-size:${Math.min(25, (116 / fmt(s.counted).length) * 1.65)}px">${s.calls ? fmt(s.counted) : "—"}</strong>
    <span>${tr("Counted tokens", "计入的 Token")}</span>
  </div><div class="parts">${buckets
    .map(
      ([key, label, n]) =>
        `<div><span class="key"><i class="${key}"></i>${label}</span><b>${fmt(n)}</b></div>`,
    )
    .join("")}</div></div>`;
}

function coverage() {
  const notes = [];
  if (replay) {
    if (!observed)
      notes.push(
        tr(
          "The transcript does not show full requests. We assume results stay until a reset or smaller input.",
          "会话日志看不到完整请求。这里假定旧结果一直保留到会话重置或输入缩短。",
        ),
      );
    if (incomplete)
      notes.push(
        tr(
          "Some calls or results could not be measured. Only measurable text is included.",
          "部分请求或结果无法完整统计，只计算能识别的文本。",
        ),
      );
    notes.push(
      replay.tokenizer === "bytes"
        ? tr(
            "Tool text is estimated from UTF-8 bytes divided by four.",
            "工具文本按 UTF-8 字节数除以 4 粗估。",
          )
        : tr("Tool text is measured separately with o200k_base.", "工具文本使用 o200k_base 单独分词。"),
    );
    if (measure.repeat_tokens)
      notes.push(
        tr(
          "Repeated text is already part of input. Caching and later behavior affect any savings.",
          "重复内容已包含在输入里。缓存和后续操作都会影响实际费用。",
        ),
      );
    const m = r.detection?.summary;
    if (m) {
      const seen = m.read + m.search + m.lookup;
      const total = seen + m.other + m.error;
      if (total)
        notes.push(
          seen
            ? tr(
                `Tool behavior could be checked for ${seen} of ${total} operations.`,
                `共记录 ${total} 次工具操作，其中 ${seen} 次可检查是否重复执行。`,
              )
            : tr(
                "The available tool records cannot establish whether the same operation ran again.",
                "现有记录无法判断工具有没有重复执行。",
              ),
        );
    }
  } else {
    notes.push(
      tr(
        "This trace describes recorded usage. It cannot confirm which text was sent again.",
        "这份调用记录可核对用量，无法确认哪些文字被反复发送。纠正重复上报只影响统计，不会直接降低费用。",
      ),
    );
  }
  return notes.join(tr(" ", ""));
}

// The audit never changes. The slider moves only later copies of one result.
let kept = plan?.keep;
function trial(action) {
  const i = plan.trace_index;
  const index = plan.result_index;
  const x = historyAt(i).results[index];
  const name = showTrace(i) + labelFor(x) + " " + localId(x);
  const share = pct(x.repeat_tokens, measure.repeat_tokens);
  const n = x.repeat_calls;
  return `<article class="card suggestion trial">
    <div class="target">
      <div class="eyebrow">${icon("aim")}${tr("Try a shorter result", "试着缩短这份结果")}</div>
      <h2>${tr(
        `One result was sent ${n === 1 ? "once more" : n + " more times"}`,
        `同一份结果又发给模型 ${n} 次`,
      )}</h2>
      <p>${tr(
        `${name} · about ${fmt(x.tokens)} tokens per copy, ${fmt(x.repeat_tokens)} in repeats (${share} of all repeats).`,
        `${name} · 每次约 ${fmt(x.tokens)} 个 Token，共重复输入 ${fmt(x.repeat_tokens)} 个，占全部重复输入的 ${share}。`,
      )}</p>
      <button class="primary" ${action({ i, index, x })}>${tr("Trace this result", "查看出现位置")}${icon("arrow")}</button>
    </div>
    <div class="control">
      <label for="keep">${tr("Keep per later copy", "后续每次保留")} <strong><span id="kept"></span> ${tr("tokens", "Token")}</strong></label>
      <input type="range" id="keep" min="0" max="${x.tokens}" value="${kept}" aria-describedby="trialHint">
      <div class="scale"><span>0</span><span>${tr("Full length", "原长度")} · ${fmt(x.tokens)}</span></div>
      <div class="effect"><span>${tr("Estimated reduction", "预计少输入")}</span><output id="cut" for="keep"></output><span>${tr("tokens", "Token")}</span></div>
      <p id="trialHint">${tr("Keep the first copy and call count fixed. Retest quality and cost.", "首次保留全文，假设调用次数不变。效果和费用需复测。")}</p>
    </div>
    <details class="calculation">
      <summary>${tr("Calculation and cache limits", "怎么算的？缓存有什么影响？")}</summary>
      <p id="math"></p><p id="cacheRange"></p>
      <p>${tr(
        "Cache counts cover whole requests. Rerun the same tasks and compare pass rates, input and output before adopting the change.",
        "缓存按整次请求统计，缩短结果会改变后续命中情况。请重跑相同任务，比较通过率、输入和输出再决定是否采用。",
      )}</p>
    </details>
  </article>`;
}

function updateTrial() {
  const h = historyAt(plan.trace_index);
  const result = h.results[plan.result_index];
  kept = Number($("keep").value);
  const cut = result.tokens - kept;
  const fewer = cut * result.repeat_calls;
  $("kept").textContent = fmt(kept);
  $("keep").setAttribute("aria-valuetext", fmt(kept) + tr(" tokens", " 个 Token"));
  $("cut").textContent = fmt(fewer);
  $("math").textContent = `(${fmt(result.tokens)} − ${fmt(kept)}) × ${result.repeat_calls} = ${fmt(fewer)}. ` +
    tr("Estimated input ", "预计总输入 ") + fmt(s.input) + " → " + fmt(s.input - fewer) + ".";
  let low = 0, high = 0;
  for (const [start, end] of result.ranges) {
    for (let n = Math.max(plan.first_call + 1, start); n <= end; n++) {
      const q = h.requests[n - 1];
      low += q.cache_read == null ? 0 : Math.max(0, cut - q.cache_read);
      high += q.cache_read == null ? cut : Math.min(cut, q.input - q.cache_read);
    }
  }
  const range = low === high ? fmt(low) : fmt(low) + "–" + fmt(high);
  $("cacheRange").textContent = tr(
    `Of these, ${range} tokens may have been outside cache reads in the original requests.`,
    `其中，原请求未命中缓存的部分约为 ${range} 个 Token。`,
  ) + (plan.unknown_cache_calls ? tr(
    ` Cache data missing for ${plan.unknown_cache_calls} calls.`,
    `有 ${plan.unknown_cache_calls} 次调用缺少缓存记录。`,
  ) : "");
}

function briefView() {
  const expanded = $("trialExtra")?.open;
  const showingMath = $("keep")?.closest(".trial").querySelector("details").open;
  const primaryTrial = plan?.available && !b && !ranked.pattern;
  const definitionsOpen = $("definitions") && !$("definitions").hidden;
  const targets = [];
  const action = (target) => `data-entry="${targets.push(target) - 1}"`;
  const [title, description] = takeaway();
  const [lead, advice, button, destination] = recommend();
  const { repeats, calls, overlaps } = ranked;
  const signal = provisional
    ? tr("Provisional totals", "用量待核实")
    : !observed && measure
      ? tr("Tool history inferred", "重复量为推算值")
      : incomplete
        ? tr("Partial coverage", "部分内容未计量")
        : "";
  const hint = demo && primaryTrial
    ? tr(
        `One result appeared in ${plan.repeat_calls + 1} calls. Move the slider to shorten later copies.`,
        `同一份结果出现在 ${plan.repeat_calls + 1} 次请求中。拖动下方滑块，试着缩短后续副本。`,
      )
    : b
      ? tr(
          "Compare tasks of similar scope. Token usage alone cannot determine cost.",
          "请对比工作量相近的任务。仅凭 Token 数不能推算实际费用。",
        )
      : tr(
          "Compare a similar run to see if usage is high.",
          "与同类任务对比，才能判断用量是否偏高。",
        );

  function ranking(entries, field, title, subtitle, glyph) {
    if (!entries.length) return "";
    const isCall = field === "counted",
      isResult = field === "repeat_tokens";
    const rows = entries.map((item) => {
      const x = item.x,
        maximum = entries[0].x[field] || 1;
      const name = isResult
        ? `${labelFor(x)} <small>${tr("ID ", "编号 ")}${localId(x)}</small>`
        : isCall && item.number
          ? tr(`Call ${item.number}`, `第 ${item.number} 次调用`)
          : esc(x.name);
      const note = isResult
        ? tr(
            `${fmt(x.repeat_calls)} ${x.repeat_calls === 1 ? "repeat" : "repeats"}`,
            `重复 ${fmt(x.repeat_calls)} 次`,
          )
        : isCall
          ? tr(
              `${fmt(x.input)} in · ${fmt(x.output)} out`,
              `输入 ${fmt(x.input)} · 输出 ${fmt(x.output)}`,
            )
          : badge(x);
      const bar = (key, n) => `<i class="${key}" style="width:${(100 * n) / maximum}%"></i>`;
      const target = field === "overlap" ? { ...item, filter: "overlap" } : item;
      return `<button class="rank" ${action(target)}>
        <span class="rname"><b>${showTrace(item.i)}${name}</b><span>${note}</span></span>
        <span class="meter" aria-hidden="true">${isCall ? bar("other", x.input) + bar("generated", x.output) : bar("repeated", x[field])}</span>
        <b>${fmt(x[field])}</b>${icon("next")}</button>`;
    });
    return `<article class="card ranking">
      <div class="rankTitle">${icon(glyph)}<h2>${title}</h2></div><p>${subtitle}</p>
      ${rows.join("")}</article>`;
  }

  const left = overlaps.length
    ? ranking(
        overlaps,
        "overlap",
        tr("Where was usage counted twice?", "哪些记录重复上报了？"),
        tr(
          "Overlapping tokens already removed from the total",
          "按已扣除的 Token 数排序，点击查看判定依据",
        ),
        "layers",
      )
    : ranking(
        repeats,
        "repeat_tokens",
        tr(
          observed ? "Which results were sent again?" : "Which results may have been retained?",
          observed ? "哪些工具结果被反复发送？" : "哪些工具结果可能被沿用？",
        ),
        tr(
          "Estimated repeated tokens by result · Select a row for evidence",
          "按重复输入量排序，点击查看各次请求中的位置",
        ),
        "echo",
      );
  const right = ranking(
    calls,
    "counted",
    tr("Which calls used the most?", "哪些调用用量最高？"),
    tr(
      "Up to five calls by total tokens · Select a row for details",
      "按输入和输出合计排序，点击查看明细（前 5 名）",
    ),
    "chart",
  );
  const failed = r.failed_gates?.length;
  $("brief").innerHTML = `
    <div class="row briefTitle"><h1>${tr("Token usage", "Token 用量分析")}</h1>
      <div class="source">${scope()}<button id="explainFigures" aria-expanded="false" aria-controls="definitions">${icon("info")}${tr("How to read this", "怎么看这些数字")}</button></div>
      ${provisional ? "" : `<button id="previewCard" class="btn" aria-haspopup="dialog">${icon("card")}${tr("Summary card", "摘要卡片")}</button>`}
    </div>
    <section class="card definitions" id="definitions" hidden>
      <div><b>${tr("What is a token?", "Token 是什么？")}</b><p>${tr(
        "The model breaks text into small units called tokens. Input counts what the model receives. Output counts what it generates, including reported reasoning.",
        "模型会把文字拆成小片段，每个片段叫一个 Token。输入是模型收到的内容，输出包括回答和已计入的推理内容。",
      )}</p></div>
      <div><b>${tr("Why does input add up?", "为什么只问了一次，输入却很多？")}</b><p>${tr(
        "One task can take several model calls. Each may carry earlier messages or tool results again. Other input is the remainder we cannot split further.",
        "一个任务可能需要多次调用模型。每次都可能带上之前的对话或工具结果。除已识别的工具结果外，无法再细分的内容归入其余输入。",
      )}</p></div>
      <div><b>${tr("What does repeated mean?", "重复发送和重复上报有什么区别？")}</b><p>${tr(
        "Sending an old result again counts toward input and does not establish a new tool run. Recording the same usage twice inflates the log total. A correction only changes the report.",
        "旧结果再次发给模型会计入输入，工具未必又执行了一次。同一次调用被记录多遍会让统计虚高，核对时要扣除多报的部分。",
      )}</p></div>
    </section>
    ${failed ? `<button class="warn alert" ${action("overview")}>${tr("Checks failed. Review details", "检查未通过，查看原因")} ${icon("next")}</button>` : ""}
    <div class="overviewCards">
    <article class="card reading">
      <div class="finding">
        <div class="eyebrow">${icon("layers")}${tr(b ? "Compared to baseline" : "Usage breakdown", b ? "与基线对比" : "用量构成")}
          ${s.calls ? `<strong class="mobileTotal">· ${fmt(s.counted)} ${tr("tokens","Token")}</strong>` : ""}
          ${signal ? `<span class="warn tag">${signal}</span>` : ""}</div>
        <h2>${esc(title)}</h2>
        <p>${esc(description)}</p>
        <div class="caution">${icon("info")}${hint}</div>
      </div>
      ${composition()}
    </article>
    ${primaryTrial ? trial(action) : `<article class="card suggestion">
      <div class="pin">${icon("aim")}</div>
      <div><h2><span>${tr("Start here", "建议先查")}</span>${lead}</h2><p>${advice}</p></div>
      <button class="primary" ${action(destination)}>${button}${icon("arrow")}</button>
    </article>`}
    ${plan?.available && !primaryTrial ? `<details id="trialExtra"><summary>${tr("Try shortening a repeated result", "试算缩短重复结果的影响")}</summary>${trial(action)}</details>` : ""}
    </div>
    <div class="rankings">${left}${right}</div>
    <div class="basis"><b>${tr("Counting notes", "统计说明")}</b><p>${coverage()}</p>
      <button ${action("overview")}>${tr("Full report", "查看详细报告")}${icon("arrow")}</button>
    </div>`;
  if ($("keep")) {
    if ($("trialExtra")) $("trialExtra").open = Boolean(expanded);
    $("keep").closest(".trial").querySelector("details").open = Boolean(showingMath);
    $("keep").oninput = updateTrial;
    updateTrial();
  }
  $("explainFigures").onclick = () => {
    $("definitions").hidden = !$("definitions").hidden;
    $("explainFigures").setAttribute("aria-expanded", !$("definitions").hidden);
  };
  if (definitionsOpen) $("explainFigures").click();
  if ($("previewCard")) $("previewCard").onclick = showCard;
  $("brief").onclick = (event) => {
    const link = event.target.closest("[data-entry]");
    if (link) inspect(targets[link.dataset.entry]);
  };
}
const pageWidth = () => (matchMedia("(max-width:660px)").matches ? 8 : 12);

// Link a costly request back to the exact result versions it carried.
function requestBreakdown(history, req) {
  const n = req.number,
    matches = [];
  if (req.repeat_tokens) {
    history.results.forEach((result, index) => {
      if (result.ranges[0]?.[0] < n && result.ranges.some(([a, b]) => a <= n && n <= b)) {
        matches.push({ result, index });
      }
    });
    matches.sort((a, b) => b.result.tokens - a.result.tokens);
  }
  const links = matches.map(
    ({ result, index }) =>
      `<button data-source="${index}" data-call="${n}">
      <span>${labelFor(result)} · ${tr("ID ", "编号 ")}${localId(result)}</span>
      <b>${fmt(result.tokens)}</b>${icon("next")}</button>`,
  );
  const hidden = matches.length - 5;
  const hiddenAmount = matches.slice(5).reduce((total, m) => total + m.result.tokens, 0);
  const other = req.input - req.first_tokens - req.repeat_tokens;
  const known = req.input != null && other >= 0 && !history.summary.excluded_calls;
  const qualifier = observed
    ? tr("Input breakdown", "输入构成估算")
    : tr("Inferred breakdown", "按会话推算输入构成");
  return `<div class="rpfocus origin">
    <b>${tr(`Call ${n}`, `第 ${n} 次调用`)} · ${qualifier}</b>
    <p>${known ? tr("Other ", "其余 ") + fmt(other) + " · " : ""}${tr("First", "首次")} ${fmt(req.first_tokens)} · ${tr("Repeated input", "重复输入")} ${fmt(req.repeat_tokens)}</p>
    ${
      links.length
        ? `<div class="sources"><strong>${tr("Repeated results", "重复输入来自哪些结果？")}</strong>
      ${links.slice(0, 5).join("")}
      ${hidden > 0 ? `<details><summary>${tr(`${hidden} more ${hidden === 1 ? "result" : "results"}`, `另有 ${hidden} 份结果`)} · ${fmt(hiddenAmount)} Token</summary>${links.slice(5).join("")}</details>` : ""}
    </div>`
        : ""
    }
    ${!known || incomplete ? tr("Text coverage may be incomplete.", "部分内容可能未统计。") : ""}
  </div>`;
}
$("detail").addEventListener("click", (event) => {
  const button = event.target.closest("[data-source]");
  if (!button) return;
  const index = Number(button.dataset.source);
  inspect({
    i: traceIndex,
    x: historyAt(traceIndex).results[index],
    index,
    inCall: Number(button.dataset.call),
  });
});
