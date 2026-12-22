"use strict";

// "AI quality" at the end of Your data (0128): the signed-in person's own report from
// ai/quality-report (0123). It loads apart from the workspace summary, so either can fail
// alone. A missing number is said to be missing, never shown as zero.
function createWorkspaceQuality({ request, expired }) {
  const NOT_ENOUGH = "Not enough data";
  const OUTCOMES = {
    proposed: "Gave a suggestion or reply",
    abstained: "AI chose not to answer",
    none: "No new tasks to suggest",
    invalid_output: "Answer could not be used",
    unavailable: "AI service was unavailable",
    misconfigured: "AI setup problem (for the app owner)",
    provider_error: "AI service refused the request",
    discarded: "Not saved because something changed meanwhile",
    failed: "FlowPilot error",
    unsettled: "Not finished",
  };
  const section = document.querySelector("#ai-quality");
  const heading = document.querySelector("#ai-quality-heading");
  const days = document.querySelector("#ai-quality-days");
  const status = document.querySelector("#ai-quality-status");
  const retry = document.querySelector("#retry-ai-quality");
  const results = document.querySelector("#ai-quality-report");
  let generation = 0;

  // Every number shown passes here, so an unexpected answer becomes the error message.
  function whole(value) {
    if (!Number.isSafeInteger(value) || value < 0) throw new TypeError("Unexpected report");
    return value;
  }

  function number(value) {
    return whole(value).toLocaleString("en-US");
  }

  function sum(values) {
    return values.reduce((total, value) => total + whole(value), 0);
  }

  function money(micro) {
    if (whole(micro) === 0) return "$0.00";
    if (micro < 10000) return "Less than $0.01";
    return "$" + (micro / 1e6).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function amount(value, unit) {
    return `${value.toLocaleString("en-US")} ${unit}${value === 1 ? "" : "s"}`;
  }

  function duration(seconds) {
    if (seconds === null) return NOT_ENOUGH;
    whole(seconds);
    if (seconds < 60) return amount(seconds, "second");
    if (seconds < 3600) return amount(Math.round(seconds / 60), "minute");
    if (seconds < 86400) return amount(Math.round(seconds / 3600), "hour");
    return amount(Math.round(seconds / 86400), "day");
  }

  function latency(ms) {
    return ms === null ? NOT_ENOUGH : amount(Math.round(whole(ms) / 100) / 10, "second");
  }

  function element(tag, text) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function table(caption, columns, rows) {
    const node = element("table");
    const head = element("thead");
    const body = element("tbody");
    const row = (cells, scope) => {
      const line = element("tr");
      cells.forEach((text, index) => {
        const cell = element(scope === "col" || index === 0 ? "th" : "td", text);
        if (cell.tagName === "TH") cell.scope = scope;
        line.append(cell);
      });
      return line;
    };
    head.append(row(["Count", ...columns], "col"));
    body.append(...rows.map(cells => row(cells, "row")));
    node.append(element("caption", caption), head, body);
    return node;
  }

  function requestTable(requests) {
    const kinds = [requests.notes, requests.email, requests.replies];
    const rows = [["All requests", ...kinds.map(kind => number(sum(Object.values(kind))))]];
    for (const [key, label] of Object.entries(OUTCOMES)) {
      if (kinds.some(kind => whole(kind[key]))) rows.push([label, ...kinds.map(kind => number(kind[key]))]);
    }
    const other = kinds.map(kind => sum(Object.keys(kind).filter(key => !(key in OUTCOMES)).map(key => kind[key])));
    if (other.some(Boolean)) rows.push(["Other", ...other.map(number)]);
    return table("AI requests", ["Pasted text", "Email", "Replies"], rows);
  }

  function suggestionTable({ from_notes, from_email }) {
    const kinds = [from_notes, from_email];
    const count = key => kinds.map(kind => number(kind[key]));
    return table("What happened to suggestions", ["Pasted text", "Email"], [
      ["Suggestions made", ...kinds.map(kind => number(kind.created))],
      ["You accepted", ...count("accepted")],
      ["You dismissed", ...count("dismissed")],
      ["Waiting for you", ...count("pending")],
      ["You corrected (also counted above)", ...count("edited_before_decision")],
      ["Typical time to decide", ...kinds.map(kind => duration(kind.median_seconds_to_decision))],
    ]);
  }

  function skippedTable({ from_notes, from_email }) {
    const kinds = [from_notes, from_email];
    // Requests made before FlowPilot kept these counts are unknown, not zero.
    const missing = kind => (whole(kind.requests_counted) === 0 && whole(kind.requests_unknown) > 0
      ? "Unknown" : NOT_ENOUGH);
    const rate = key => kinds.map((kind) => {
      const share = kind[key + "_rate"];
      if (share === null) return missing(kind);
      if (typeof share !== "number") throw new TypeError("Unexpected report");
      return `${Math.round(share * 100)}% (${number(kind[key])} of ${number(kind.candidates)})`;
    });
    const rows = [
      ["Possible tasks found", ...kinds.map(kind => (whole(kind.requests_counted) ? number(kind.candidates) : missing(kind)))],
      ["Repeated an open task", ...rate("duplicate")],
      ["Not backed by the text", ...rate("ungrounded")],
      ["Not a task", ...rate("not_task")],
    ];
    if (kinds.some(kind => whole(kind.requests_unknown))) {
      rows.push(["Requests with no skip record (left out of percentages)",
        ...kinds.map(kind => number(kind.requests_unknown))]);
    }
    return table("Tasks the AI found but FlowPilot skipped", ["Pasted text", "Email"], rows);
  }

  function totals({ reply_drafts: replies, cost, latency_ms: speed }) {
    const list = element("dl");
    for (const [label, value] of [
      ["Replies the AI wrote", number(replies.ai_filled)],
      ["Then edited (these three can overlap)", number(replies.edited_after_fill)],
      ["Then approved", number(replies.approved_after_fill)],
      ["Then saved to Gmail", number(replies.saved_after_fill)],
      ["Your estimated spend in this period", money(cost.window_microusd)],
      ["Your estimated spend this month (UTC)", money(cost.this_month_microusd)],
      ["Monthly AI budget when AI is on, shared by everyone", money(cost.monthly_budget_microusd)],
      ["Typical AI response time", latency(speed.p50)],
      ["Slow response time (95% were faster)", latency(speed.p95)],
      ["Requests timed", number(speed.count)],
    ]) list.append(element("dt", label), element("dd", value));
    return list;
  }

  async function load() {
    const version = ++generation;
    results.replaceChildren();
    retry.hidden = true;
    status.textContent = "Loading AI quality…";
    try {
      const report = await request("ai/quality-report?days=" + encodeURIComponent(days.value));
      if (version !== generation) return;
      const parts = [
        requestTable(report.requests), suggestionTable(report.suggestions),
        skippedTable(report.candidates), element("h4", "Replies, spend and speed"), totals(report),
      ];
      const period = `in the last ${amount(whole(report.window.days), "day")}.`;
      const asked = sum(Object.values(report.requests).flatMap(kind => Object.values(kind)));
      results.replaceChildren(...parts);
      status.textContent = asked ? `Showing AI use ${period}` : `No AI requests ${period}`;
    } catch (failure) {
      if (version !== generation || expired(failure)) return;
      if (failure === 404) {
        // Retry focused this section's heading, which is about to be hidden.
        if (section.contains(document.activeElement)) document.querySelector("#data-heading").focus();
        section.hidden = true;
        status.textContent = "";
        return;
      }
      status.textContent = "Could not load AI quality.";
      retry.hidden = false;
    }
  }

  days.addEventListener("change", () => void load());
  retry.addEventListener("click", () => {
    heading.focus();
    void load();
  });

  return {
    clear() {
      generation += 1;
      section.hidden = retry.hidden = true;
      status.textContent = "";
      results.replaceChildren();
      days.value = "30";
    },
    show() {
      section.hidden = false;
      void load();
    },
  };
}
