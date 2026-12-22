"use strict";
async function governance(method = "GET") {
  const panel = $("evaluation-data");
  panel.replaceChildren();
  if (projects.find(p => p.id === project)?.role !== "owner") {
    empty(panel, "Workspace owner access required");
    return
  }
  const launch = button("Run synthetic evaluation", () => governance("POST"));
  launch.disabled = true;
  panel.append(launch, el("p", method === "POST" ? "Running local workflows..." : "Loading history..."));
  let data;
  try {
    data = await api(path("/evaluations"), {method});
  } finally {
    launch.disabled = false;
    launch.nextSibling?.remove()
  }
  panel.append(el("h3", "Run history"), el("p", "Live evaluation and human-reviewed results: Not evaluated"));
  if (!data.runs.length) panel.append(el("p", "Not evaluated"));
  for (const [index, item] of data.runs.entries()) {
    const entry = el("details");
    entry.open = index === 0;
    entry.append(el("summary", new Date(item.created * 1000).toLocaleString() + " / " + item.dataset + " / Mock evaluation"));
    entry.append(el("p", "Rules and extractive RAG use local data. AI and agent use scripted responses. Rates range from 0 to 1."));
    entry.append(el("p", item.failed.length ? "Failed examples or checks: " + item.failed.join(", ") : "All proposed thresholds met"));
    for (const [name, value] of Object.entries(item.metrics)) {
      const gate = item.thresholds[name];
      entry.append(row(name, String(value) + (gate ? " / minimum " + gate.minimum + (gate.met ? " met" : " missed") : "")))
    }
    panel.append(entry)
  }
  panel.append(el("h3", "Recent guardrail events and model usage"));
  if (!data.events.length) panel.append(el("p", "No recorded events"));
  for (const event of data.events) {
    const fields = [event.execution, event.ms + " ms", event.provider, event.model];
    for (const key of ["input_tokens", "output_tokens", "total_tokens", "estimated_cost"]) {
      if (event[key] != null) fields.push(key + " " + event[key])
    }
    panel.append(row([event.workflow, event.stage, event.outcome].join(" / "), fields.filter(Boolean).join(" | ")))
  }
}

const groups = [
  ["Overview", [
    ["overview", "Overview", "▦"]
  ]],
  ["Knowledge & Sources", [
    ["ingestion", "Document Ingestion", "⇧"],
    ["library", "Document Library", "▤"],
    ["chat", "Knowledge Assistant", "◌"]
  ]],
  ["Data Engineering", [
    ["mapping", "Mapping Analyzer", "⇄"],
    ["tests", "ETL Test Generator", "☑"],
    ["sql_review", "SQL Optimizer", "⌘"],
    ["compare", "Change Impact Analyzer", "∆"],
    ["reconcile", "Data Reconciliation", "≋"],
    ["documentation", "Documentation Assistant", "✎"]
  ]],
  ["Operations", [
    ["governance", "AI Evaluation & Governance", "G"],
    ["connections", "Connections", "⚯"],
    ["reports", "Jobs & Reports", "▥"],
    ["members", "Access & Audit", "⚿"]
  ]],
  ["Account", [
    ["change-password", "Change Password", "⚿"]
  ]]
];
const titles = {
  analysis: "Document Analysis"
};
const forms = {};
let preferences;
for (const [label, items] of groups) {
  const menu = el("details");
  menu.open = true;
  menu.append(el("summary", label));
  for (const [id, title, icon] of items) {
    titles[id] = title;
    const link = el("button", title, "nav");
    link.dataset.view = id;
    const glyph = el("span", icon);
    glyph.setAttribute("aria-hidden", "true");
    link.prepend(glyph);
    menu.append(link);
  }
  $("navigation").append(menu)
}

function show(view) {
  if (current === "change-password") $("password-form").reset();
  current = view;
  document.querySelectorAll(".view").forEach(n => n.hidden = n.id !== view);
  document.querySelectorAll(".nav").forEach(n => {
    const active = n.dataset.view === (view === "analysis" ? "library" : view);
    n.classList.toggle("active", active);
    if (active) n.parentElement.open = true
  });
  $("heading").textContent = titles[view];
  if (view === "governance") run(() => governance())();
  if (view === "ingestion" && project) run(async () => {
    $("folder").textContent = (await api(path("/folder"))).path
  })();
  window.scrollTo(0, 0)
}

function populate(select, items, placeholder) {
  const prior = Array.from(select.selectedOptions, o => o.value);
  select.replaceChildren();
  if (!select.multiple) select.append(new Option(placeholder, ""));
  for (const d of items) {
    const option = new Option(d.filename + " · " + d.revision, d.id);
    option.selected = prior.includes(d.id);
    select.append(option)
  }
}

function listDocs() {
  const ready = docs.filter(d => d.status === "parsed");
  const mappings = ready.filter(d => d.kind === "mapping");
  for (const [id, f] of Object.entries(forms)) {
    const items = ["mapping", "tests"].includes(id) ? mappings : id === "sql_review" ? ready.filter(d => d
        .kind === "sql") : id === "reconcile" ? ready.filter(d => ["table", "mapping"].includes(d.kind)) :
      ready;
    const msg = items.length ? "Choose a document" : "Ingest compatible documents first";
    populate(f.elements.first, items, msg);
    populate(f.elements.second, items, msg);
    populate(f.elements.mapping, mappings, "No mapping");
    f.querySelector("button").disabled = !items.length;
    if (id === "sql_review" && !items.length) f.elements.first.append(new Option(msg, ""));
  }
  renderLibrary()
}

function renderLibrary() {
  const n = $("docs-list");
  n.replaceChildren();
  const term = $("search").value.toLowerCase(),
    cat = $("filter").value;
  for (const d of docs) {
    if ((cat && d.category !== cat) || !(d.filename + " " + d.revision).toLowerCase().includes(term))
  continue;
    n.append(row(d.filename, d.category + " · v" + d.revision + " · " + d.source + " / " + d.chunk_count + " chunks / " + d.index_status, button("Details", () =>
      details(d)), d.status))
  }
  if (!n.children.length) empty(n, "No matching documents")
}
async function details(d) {
  const n = $("preview"),
    card = el("div", undefined, "panel");
  card.append(el("h2", d.filename), el("pre", JSON.stringify(d, null, 2), "json"), el("h3",
    "Version history"));
  for (const v of docs.filter(x => x.filename === d.filename)) card.append(button(v.revision, () => details(
    v)));
  const role = projects.find(p => p.id === project)?.role;
  if (d.status === "parsed") {
    const pages = await api(path("/documents/" + d.id));
    card.append(el("h3", "Preview"), el("pre", pages.map(p => p.location + "\n" + p.text).join("\n\n")
      .slice(0, 30000), "json"))
  }
  const actions = el("div", undefined, "actions");
  if (["owner", "engineer"].includes(role) && d.source !== "LEGACY") actions.append(button("Reprocess",
    async () => {
      await api(path("/documents/" + d.id + "/reprocess"), {
        method: "POST"
      });
      await refresh();
      await details(docs.find(x => x.id === d.id))
    }));
  if (["owner","engineer"].includes(role) && d.status === "parsed") actions.append(button("Reindex", async () => {
    const x = await api(path("/documents/" + d.id + "/reindex"), {method:"POST"});
    await refresh();
    notice("Vector index " + x.index_status);
    await details(docs.find(v => v.id === d.id))
  }));
  if (role === "owner") actions.append(button("Archive version", async () => {
    if (!confirm("Remove this version from active use? Stored originals and reports are retained."))
      return;
    await api(path("/documents/" + d.id), {
      method: "DELETE"
    });
    n.replaceChildren();
    await refresh()
  }));
  card.append(actions);
  n.replaceChildren(card);
  card.scrollIntoView()
}

function outcome(x) {
  return row(x.filename, (x.errors || []).map(e => e.message).join(", ") || x.reason || x.repository
    ?.commit || x.revision || "", null, x.duplicate ? "duplicate" : x.status || "accessible")
}
async function uploadFiles(files) {
  if (!project) throw Error("Select a workspace");
  const container = $("outcomes"),
    target = project;
  container.replaceChildren();
  for (const file of Array.from(files)) {
    if (target !== project) return;
    const data = new FormData($("upload"));
    data.set("file", file);
    const progress = row(file.name, "Uploading and parsing…");
    container.append(progress);
    try {
      progress.replaceWith(outcome({
        filename: file.name,
        ...await api(path("/documents"), {
          method: "POST",
          body: data
        })
      }))
    } catch (error) {
      progress.replaceWith(row(file.name, error.message, null, "failed"))
    }
  }
  $("files").value = "";
  await refresh()
}
$("upload").onsubmit = run(() => uploadFiles($("files").files));
$("drop").ondragover = e => {
  e.preventDefault();
  $("drop").classList.add("over")
};
$("drop").ondragleave = () => $("drop").classList.remove("over");
$("drop").ondrop = run(e => {
  $("drop").classList.remove("over");
  return uploadFiles(e.dataTransfer.files)
});
$("scan").onclick = run(async () => {
  const query = new URLSearchParams({
    category: $("category").value,
    revision: $("upload").elements.revision.value
  });
  empty($("outcomes"), "Scanning workspace folder…");
  const results = await api(path("/scan?" + query), {
    method: "POST"
  });
  $("outcomes").replaceChildren(...results.map(outcome));
  if (!results.length) empty($("outcomes"), "Folder is empty");
  await refresh()
});
$("azure").onsubmit = run(async e => {
  const data = Object.fromEntries(new FormData(e.target));
  data.sample = data.mode === "sample";
  delete data.mode;
  empty($("azure-list"), "Checking repository…");
  const results = await api(path("/azure?probe=" + (e.submitter.value === "test")), {
    method: "POST",
    body: data
  });
  $("azure-list").replaceChildren(...results.map(outcome));
  await refresh()
});
$("search").oninput = renderLibrary;
$("filter").onchange = renderLibrary;

let toolReady=false, modelReady=false;

function updateAgentModes() {
  const ready = toolReady && modelReady;
  $("agent-status").textContent = ready ? "Agentic investigation available for this workspace." :
    "Agent mode requires successful MCP and model connection tests.";
  for (const form of [forms.sql_review,forms.tests,forms.reconcile,$("ask")]) {
    const select = form.elements.mode;
    select.querySelector('option[value="agent"]')?.remove();
    if (ready) select.append(new Option("Agentic investigation","agent"))
  }
}

function resetConnections() {
  toolReady=false;
  modelReady=false;
  $("mcp-status").textContent = preferences.mcp_enabled ? "DEC-local / stdio / Untested" : "Local MCP disabled in configuration.";
  $("mcp-discovery").replaceChildren();
  updateAgentModes()
}

function showInvestigation(parent,events) {
  if (!events?.length) return;
  const section=el("details");
  section.append(el("summary", events[0].agent + " Agent / " + events.at(-1).status));
  for (const event of events) {
    section.append(el("p",event.tool ?
      [event.server,event.tool,event.status,event.ms+" ms",event.rows+" rows"].join(" / ") : event.status));
    for (const ref of event.references) section.append(el("small","Document " + ref.document_id + " / chunk " + ref.chunk))
  }
  parent.append(section)
}

function setupWorkflows() {
  if (preferences.mcp_enabled) $("mcp-actions").append(button("Test MCP connection",async () => {
    const selected=project;
    toolReady=false;
    updateAgentModes();
    $("mcp-discovery").replaceChildren();
    $("mcp-status").textContent="Discovering tools...";
    const result=await api(path("/mcp/probe"),{method:"POST"});
    if (selected!==project) return;
    toolReady=result.connected;
    $("mcp-status").textContent=toolReady ? result.server+" / Connected / "+result.tools.length+" tools" : "Connection failed. Check local API and MCP settings.";
    for (const tool of result.tools) {
      const detail=el("details");
      detail.append(el("summary",tool.name),el("p",tool.description),el("p",[tool.scope,tool.permission+" permission",tool.access+" only"].join(" / ")));
      $("mcp-discovery").append(detail)
    }
    updateAgentModes()
  }));
  const info = el("p", preferences.profile + " / " + preferences.provider + " / " + (preferences.model || "No model configured") + (preferences.enabled ? " / enabled" : " / disabled"));
  $("connections").append(info,button("Test LLM connection",async () => {
    const selected=project;
    modelReady=false;
    updateAgentModes();
    const result = await api(path("/connection-test"),{method:"POST"});
    if (selected!==project) return;
    modelReady=result.status==="ok";
    updateAgentModes();
    notice(result.provider + " / " + result.status + " / " + result.latency_ms + " ms")
  }));
  $("filter").append(new Option("All categories", ""));
  for (const cat of preferences.categories) {
    const name = ({
      BRD: "Business Requirements Document (BRD)",
      FSD: "Functional Specification Document (FSD)",
      PDM: "Physical Data Model (PDM)"
    })[cat] || cat;
    for (const id of ["filter", "category","ask-category"]) $(id).append(new Option(name, cat))
  }
  $("category").value = "Other";
  const {
    minimum,
    maximum,
    strong
  } = preferences;
  $("policy").textContent = minimum + "–" + maximum + " characters, including a letter and digit." + (strong ?
    " Use both cases and a special character." : "");
  for (const [id, , description] of kinds) {
    const page = $("workflow").content.firstElementChild.cloneNode(true);
    page.id = id;
    $("workspace").append(page);
    const f = forms[id] = page.querySelector("form");
    if (["sql_review","tests","mapping","reconcile"].includes(id)) {
      const label = el("label","Review mode"), select = el("select");
      select.name = "mode";
      select.append(new Option("Rule-based","rules"),new Option("AI-enhanced","ai"));
      label.append(select);
      f.prepend(label)
    }
    const pair = ["compare", "reconcile"].includes(id),
      sql = id === "sql_review";
    f.elements.second.parentElement.hidden = !pair;
    f.elements.second.required = pair;
    f.elements.keys.parentElement.hidden = id !== "reconcile";
    f.elements.keys.required = id === "reconcile";
    f.elements.mapping.parentElement.hidden = !sql;
    f.elements.first.multiple = sql;
    if (sql) {
      f.querySelector("details").hidden = false;
      for (const [code, title] of Object.entries(preferences.rules)) {
        const label = el("label", title),
          box = el("input");
        box.type = "checkbox";
        box.value = code;
        box.defaultChecked = true;
        label.prepend(box);
        f.querySelector(".rules").append(label)
      }
      page.querySelector(".actions").append(button("Azure DevOps", () => show("connections")))
    }
    page.querySelector(".description").textContent = description + (sql ?
      " Select up to 20 scripts with Ctrl or Shift." : "");
    const tile = button("", () => show(id));
    tile.className = "tile";
    tile.append(el("strong", titles[id]), el("p", description));
    $("tiles").append(tile);
    f.onsubmit = run(async () => {
      const ids = Array.from(f.elements.first.selectedOptions, o => o.value);
      if (pair) ids.push(f.elements.second.value);
      const body = {
        kind: id, mode: f.elements.mode?.value || "rules",
        document_ids: ids,
        keys: f.elements.keys.value.split(",").map(x => x.trim()).filter(Boolean),
        prior: f.elements.prior.value || null,
        mapping_id: f.elements.mapping.value || null,
        disabled_rules: Array.from(f.querySelectorAll("input[type=checkbox]:not(:checked)"), b => b
          .value)
      };
      const job = await api(path("/jobs"), {
        method: "POST",
        body
      });
      f.elements.prior.value = "";
      f.elements.prior.parentElement.hidden = true;
      notice("Draft job queued. Refresh to check its status.");
      show("reports");
      await loadReports();
      const original = project;
      for (let i = 0; i < 15 && project === original && current === "reports"; i++) {
        await new Promise(resolve => setTimeout(resolve, 1200));
        if (project !== original || current !== "reports") break;
        await loadReports();
        if (reports.some(x => x.id === job.id)) break
      }
    })
  }
  document.querySelectorAll("[data-go]").forEach(b => b.onclick = () => show(b.dataset.go))
}

function revise(x) {
  const f = forms[x.kind];
  show(x.kind);
  for (const o of f.elements.first.options) o.selected = x.result.source_ids.includes(o.value);
  if (!f.elements.first.multiple) f.elements.first.value = x.result.source_ids[0];
  f.elements.second.value = x.result.source_ids[1] || "";
  f.elements.mapping.value = x.result.mapping_id || "";
  f.elements.prior.parentElement.hidden = false;
  f.elements.prior.value = x.id;
  notice("Select revised inputs to address reviewer feedback.")
}

function present(card, result) {
  for (const [key, title] of Object.entries({
      issues: "Issues",
      rows: "Mapping rows",
      changes: "Changes",
      test_cases: "Draft checks",
      mappings: "Specification",
      mismatches: "Differences",
      sections: "Excerpts"
    })) {
    const items = result[key];
    if (!Array.isArray(items) || !items.length || result.findings) continue;
    card.append(el("h3", title + " · " + items.length));
    for (const v of items.slice(0, 80)) {
      const detail = el("details");
      const label = v.category || v.issue || v.target || v.location || v.key || [v.source_column, v
        .target_column
      ].join(" → ");
      detail.append(el("summary", [v.id, label, v.status, v.sheet, v.row].filter(Boolean).join(" · ")), el(
        "pre", v.sql ? [v.target, v.expected, v.rationale, v.sql].join("\n") : JSON.stringify(v, null, 2),
        "json"));
      card.append(detail)
    }
  }
  for (const warning of result.test_cases ? result.warnings : []) card.append(el("p", warning, "muted"));
  for (const r of result.reviews || [result]) {
    if (r.mode) card.append(el("h3", r.mode + " / " + r.ai_status));
    for (const a of r.ai_recommendations || []) {
      card.append(el("h4", a.file + " / " + a.section + " / line " + a.line + " / " + a.issue),
        el("p","Assumptions / "+(a.assumptions.join(" / ") || "None stated")),el("p","Semantic risks / "+a.semantic_risks.join(" / ")),
        el("pre","Original SQL\n"+a.original_sql,"json"),el("pre","Recommendation\n"+(a.suggested_sql || a.remediation),"json"),el("p",a.explanation))
    }
    showInvestigation(card,r.investigation);
    if (r.hypotheses) {
      card.append(el("h3","Unverified root-cause hypotheses"));
      for (const h of r.hypotheses) card.append(el("h4",h.cause),el("p",h.confidence+" confidence / "+h.uncertainty),
        el("p",h.next_steps.join(" / ")),el("pre",h.diagnostic_sql || "No diagnostic query proposed","json"))
    }
    if (r.ai_evidence?.length) {
      const evidence = el("details");
      evidence.append(el("summary","Observed evidence"));
      for (const hit of r.ai_evidence) evidence.append(el("p", hit.filename+" / v"+hit.revision+" / "+hit.location),el("pre",hit.content,"json"));
      card.append(evidence)
    }
    if (r.ai_scenarios) card.append(el("h3","AI-generated scenarios"),el("pre", JSON.stringify(r.ai_scenarios,null,2),"json"));
    if (!r.findings || !Array.isArray(r.warnings)) continue;
    card.append(el("p", r.summary + " " + r.execution), el("p", r.warnings.join(" ")));
    for (const item of r.findings) {
      const box = el("details"),
        pair = el("div", undefined, "pair");
      box.append(el("summary", item.file + " · " + item.section + " · line " + item.line + " · " + item.rule +
        " · " + item.category + " · " + item.severity));
      pair.append(el("pre", "Original\n" + item.original, "json"), el("pre", "Recommendation\n" + item
        .recommendation + (item.suggested_sql ? "\n\nConditional template (verify semantics)\n" + item
          .suggested_sql : ""), "json"));
      box.append(pair, el("p", item.explanation + " Potential benefit — " + item.benefit + ". Confidence " +
        item.confidence + (item.runtime_validation ? ". Validate at runtime." : ".")));
      card.append(box)
    }
    const preview = el("details");
    preview.append(el("summary", "Formatted preview"), el("pre", r.formatted, "json"));
    card.append(preview)
  }
  const raw = el("details");
  raw.open = !result.execution || !result.findings;
  raw.append(el("summary", "Full report"), el("pre", JSON.stringify(result, null, 2), "json"));
  card.append(raw)
}
$("password-shortcut").onclick = run(() => show("change-password"));
if (sessionStorage.getItem("dec-password-changed")) {
  sessionStorage.removeItem("dec-password-changed");
  notice("Password changed. Sign in with your new password.")
}
$("password-form").onsubmit = run(async e => {
  const body = Object.fromEntries(new FormData(e.target)),
    p = body.password;
  if (p !== body.confirm) throw Error("New passwords do not match.");
  if (p === body.current) throw Error("Choose a different password.");
  delete body.confirm;
  if ([...p].length < preferences.minimum || [...p].length > preferences.maximum || !/[a-zA-Z]/.test(
    p) || !/[0-9]/.test(p) || (preferences.strong && (!/[A-Z]/.test(p) || !/[a-z]/.test(p) || !
      /[^a-zA-Z0-9 ]/.test(p)))) throw Error($("policy").textContent);
  await api("/password", {
    method: "PUT",
    body
  });
  sessionStorage.removeItem("dec-token");
  sessionStorage.setItem("dec-password-changed", "1");
  location.reload()
});

$("project").onchange = run(async () => {
  project = $("project").value;
  await start()
});
document.querySelectorAll(".nav").forEach(n => n.onclick = run(async () => {
  show(n.dataset.view);
  if (current === "reports") await loadReports();
  if (current === "members") await loadMembers()
}));
if (token) start().catch(() => {
  sessionStorage.removeItem("dec-token");
  token = "";
  location.reload()
});
