"use strict";
const $ = id => document.getElementById(id);
const el = (tag, text, cls) => {
  const n = document.createElement(tag);
  if (text !== undefined) n.textContent = text;
  if (cls) n.className = cls;
  return n
};
const kinds = [
  ["mapping", "Mapping analyzer", "Inspect source-to-target fields, rules, data types and mapping gaps."],
  ["tests", "ETL test generator",
    "Create draft Spark SQL checks for keys, required fields and type conversion."
  ],
  ["compare", "Change impact analyzer", "Diff two mapping versions or compare technical document text."],
  ["sql_review", "SQL Optimizer",
    "Review Databricks SQL structure, dependencies and potential performance risks."
  ],
  ["reconcile", "Reconciliation", "Compare two tabular snapshots using declared business keys."],
  ["documentation", "Documentation assistant", "Generate a technical specification draft."],
  ["analysis", "Document analysis", "Produce extractive notes and source sections."]
];
let token = sessionStorage.getItem("dec-token") || "",
  project = "",
  projects = [],
  docs = [],
  reports = [],
  user = null,
  current = "overview",
  conversation = null;

function notice(s, error = false) {
  $("notice").textContent = s;
  $("notice").className = error ? "error" : "";
  $("notice").hidden = false
}
async function api(path, options = {}) {
  const headers = {
    ...(options.headers || {})
  };
  if (token) headers.Authorization = "Bearer " + token;
  if (options.body && !(options.body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(options.body)
  }
  const scope = project;
  const response = await fetch("/api" + path, {
    ...options,
    headers
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw Error(typeof data.detail === "string" ? data.detail : response.statusText)
  }
  const data = await response.json();
  if (scope !== project && path.startsWith("/projects/")) throw Error("Workspace changed");
  return data
}
const path = s => "/projects/" + project + s;

function run(fn) {
  return async e => {
    if (e) e.preventDefault();
    $("notice").hidden = true;
    try {
      await fn(e)
    } catch (ex) {
      notice(ex.message, true)
    }
  }
}

function row(a, b, action, status) {
  const n = el("div", undefined, "table-row"),
    details = el("div");
  details.append(el("strong", a), el("small", b));
  n.append(details);
  if (status) n.append(el("span", status, "status " + status));
  if (action) n.append(action);
  return n
}

function button(label, click) {
  const b = el("button", label, "secondary");
  b.type = "button";
  b.onclick = run(click);
  return b
}

function empty(node, label) {
  node.replaceChildren(el("p", label, "muted"))
}
async function loadReports() {
  if (!project) return;
  const [jobs, rs] = await Promise.all([api(path("/jobs")), api(path("/reports"))]);
  reports = rs;
  for (const [kind] of kinds) {
    const n = $(kind).querySelector(".results");
    n.replaceChildren(el("h2", "Recent activity"));
    for (const item of jobs.filter(j => j.kind === kind).slice(0, 5)) n.append(row(titles[kind], item
      .error || new Date(item.created * 1000).toLocaleString(), rs.some(x => x.id === item.id) ? button(
        "Open", async () => {
          show("reports");
          await openReport(item.id)
        }) : null, item.state))
  }
  $("stat-reports").textContent = rs.length;
  $("stat-pending").textContent = rs.filter(r => r.status === "pending").length;
  const j = $("jobs-list"),
    r = $("report-list");
  j.replaceChildren();
  r.replaceChildren();
  for (const item of jobs) {
    j.append(row(titles[item.kind], item.error || new Date(item.created * 1000)
      .toLocaleString(), null, item.state));
    if (item.state === "failed" && item.attempts < 3 && item.author === user.id)
      j.append(button("Resume execution",async () => {
        await api(path("/jobs/" + item.id + "/retry"), {method:"POST"});
        await loadReports()
      }));
    const g = item.graph;
    if (!g) continue;
    const trace = el("details", undefined, "graph-trace");
    trace.append(el("summary", g.current_node.replaceAll("_"," ") + " / " +
      (item.report_status === "pending" ? "Awaiting independent review" : item.report_status || item.state)));
    trace.append(el("p", "Execution " + g.execution_id),
      el("p", "LLM calls " + g.calls + " / Tokens " + (g.tokens ?? "unavailable") +
        " / Retries " + g.retries + " / Validation failures " + g.failures));
    const steps = el("ol");
    for (const step of g.completed) steps.append(el("li",step.node.replaceAll("_"," ") + " / " + step.ms + " ms"));
    showInvestigation(trace,g.investigation);
    trace.append(el("p",g.completed.map(step=>step.node.replaceAll("_"," ")).join(" -> ")),steps);
    j.append(trace)
  }
  for (const item of rs) r.append(row(titles[item.kind], new Date(item.created * 1000).toLocaleString(),
    button("Open", () => openReport(item.id)), item.status));
  if (!jobs.length) empty(j, "No jobs submitted");
  if (!rs.length) empty(r, "No reports yet")
}
async function loadMembers() {
  if (!project) return;
  try {
    const [ms, as] = await Promise.all([api(path("/members")), api(path("/audit"))]);
    $("members-list").replaceChildren(...ms.map(m => row(m.name, m.role)));
    $("audit-list").replaceChildren(...as.map(a => row(a.event, new Date(a.created * 1000)
    .toLocaleString() + " · " + a.detail)))
  } catch (e) {
    empty($("members-list"), "Project owner access only");
    empty($("audit-list"), "Project owner access only")
  }
}
async function refresh() {
  if (!project) return;
  docs = await api(path("/documents"));
  $("stat-docs").textContent = docs.length;
  listDocs();
  await loadReports();
  if (current === "members") await loadMembers()
}
async function start() {
  if (!preferences) {
    preferences = await api("/preferences");
    setupWorkflows()
  }
  for (const id of ["evaluation-data", "outcomes", "azure-list", "folder", "preview", "members-list", "audit-list",
      "jobs-list", "report-list"
    ]) $(id).replaceChildren();
  for (const f of Object.values(forms)) {
    f.reset();
    f.elements.prior.value = "";
    f.elements.prior.parentElement.hidden = true;
    f.parentElement.parentElement.querySelector(".results").replaceChildren()
  }
  $("password-form").reset();
  $("grant").reset();
  $("upload").reset();
  $("category").value = "Other";
  $("azure").reset();
  $("filter").value = "";
  $("search").value = "";
  $("ask").reset();
  resetConnections();
  docs = [];
  reports = [];
  listDocs();
  user = await api("/me");
  projects = await api("/projects");
  $("identity").textContent = user.name;
  $("signed-nav").hidden = false;
  $("logout").hidden = false;
  $("login-view").hidden = true;
  $("workspace").hidden = false;
  $("project").replaceChildren(new Option("Select workspace", ""));
  $("project").options[0].disabled = true;
  for (const p of projects) $("project").append(new Option(p.name, p.id));
  project = projects.find(x => x.id === project)?.id || projects[0]?.id || "";
  $("project").value = project;
  $("role").textContent = projects.find(x => x.id === project)?.role || "No workspace selected";
  $("report-detail").replaceChildren();
  $("answer").replaceChildren();
  conversation = null;
  show("overview");
  if (project) await refresh();
  else notice("Create a workspace to begin.")
}
$("login").onsubmit = run(async e => {
  const f = Object.fromEntries(new FormData(e.target));
  token = (await api("/login", {
    method: "POST",
    body: f
  })).token;
  sessionStorage.setItem("dec-token", token);
  e.target.reset();
  await start()
});
$("logout").onclick = run(async () => {
  await api("/logout", {
    method: "POST"
  });
  sessionStorage.removeItem("dec-token");
  location.reload()
});
$("new-project").onclick = run(async () => {
  const name = prompt("Workspace name");
  if (!name) return;
  project = (await api("/projects", {
    method: "POST",
    body: {
      name
    }
  })).id;
  await start()
});
$("refresh").onclick = run(refresh);
$("new-chat").onclick = () => {
  conversation = null;
  $("answer").replaceChildren();
  $("ask").reset()
};
$("ask").onsubmit = run(async e => {
  if (!project) throw Error("Select a workspace");
  const x = await api(path("/chat"), {
    method: "POST",
    body: {
      ...Object.fromEntries([...new FormData(e.target)].filter(([,v]) => v !== "")),
      conversation_id: conversation
    }
  });
  conversation = x.conversation_id;
  const n = $("answer");
  const card = el("div", undefined, "answer");
  card.append(el("h3", "Answer · " + x.mode), el("p", x.answer));
  showInvestigation(card,x.investigation);
  if (x.execution) card.append(el("p", x.execution.provider + " / " + x.execution.status));
  for (const gap of x.missing_information || []) card.append(el("p", "Missing information / " + gap));
  for (const c of x.citations) {
    const item = el("div", undefined, "citation");
    item.append(el("strong", c.filename + " v" + c.revision + " · " + c.location), el("p", c.content));
    card.append(item)
  }
  n.append(card)
});
async function openReport(id) {
  const x = await api(path("/reports/" + id));
  const n = $("report-detail");
  n.replaceChildren();
  const card = el("div", undefined, "panel");
  card.append(el("h2", titles[x.kind] + " · " + x.status), el("p", x.result.summary || ""));
  if (x.result.review_required?.length) {
    card.append(el("h3","Reviewer checklist"));
    for (const reason of x.result.review_required) card.append(el("p",reason));
    card.append(el("p","Request changes to ask the author for clarification before approval."));
  }
  present(card, x.result);
  if (x.note) card.append(el("p", "Reviewer feedback: " + x.note));
  const actions = el("div", undefined, "actions");
  for (const fmt of ["json", "docx", "pdf"]) actions.append(button("Export " + fmt.toUpperCase(),
async () => {
      const res = await fetch("/api" + path("/reports/" + id + "/export?format=" + fmt), {
        headers: {
          Authorization: "Bearer " + token
        }
      });
      if (!res.ok) throw Error("Export failed");
      const url = URL.createObjectURL(await res.blob());
      const a = el("a");
      a.href = url;
      a.download = "dec-" + id + "." + fmt;
      a.click();
      URL.revokeObjectURL(url)
    }));
  const role = projects.find(p => p.id === project)?.role;
  if (x.status === "pending" && ["owner", "reviewer"].includes(role) && x.author !== user.id) {
    actions.append(button("Approve", async () => {
      await api(path("/reports/" + id + "/review"), {
        method: "PUT",
        body: {
          status: "approved"
        }
      });
      await loadReports();
      await openReport(id)
    }), button("Request changes", async () => {
      const note = prompt("Reviewer feedback");
      if (!note) return;
      await api(path("/reports/" + id + "/review"), {
        method: "PUT",
        body: {
          status: "changes_requested",
          note
        }
      });
      await loadReports();
      await openReport(id)
    }))
  }
  if (x.status === "changes_requested" && x.author === user.id) actions.append(button("Prepare revision",
  () => revise(x)));
  card.append(actions);
  n.append(card);
  n.scrollIntoView({
    behavior: "smooth"
  })
}
$("grant").onsubmit = run(async e => {
  await api(path("/members"), {
    method: "POST",
    body: Object.fromEntries(new FormData(e.target))
  });
  notice("Permissions granted");
  await loadMembers()
});
