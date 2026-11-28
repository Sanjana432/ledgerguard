"use strict";

const byId = id => document.getElementById(id);
const currency = new Intl.NumberFormat("en-IN", {style: "currency", currency: "INR"});
const integer = new Intl.NumberFormat("en-IN");
const labels = {
  matched: "Matched",
  duplicate_statement: "Duplicate lines",
  amount_mismatch: "Amount mismatch",
  missing_statement: "Missing on statement",
  missing_ledger: "Missing in ledger",
};
const PAGE_SIZE = 10;
const MAX_AMOUNT_MINOR = 1000000000;
const filters = [...document.querySelectorAll("[data-filter]")];
const submitButtons = [...document.querySelectorAll("form button")];
let report;
let statement = {name: "Synthetic processor statement", csv: null};
let activeFilter = "all";
let selected;
let page = 0;
let busy = false;

function money(minor) {
  return minor === null ? "—" : currency.format(minor / 100);
}

function count(number, singular, plural = singular + "s") {
  return integer.format(number) + " " + (number === 1 ? singular : plural);
}

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className !== undefined) element.className = className;
  return element;
}

function message(id, text, state) {
  const element = byId(id);
  element.textContent = text;
  element.dataset.state = state;
}

function setBusy(value) {
  busy = value;
  for (const button of submitButtons) button.disabled = value;
}

async function api(path, data) {
  const response = await fetch(path, data === undefined ? undefined : {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(data),
  });
  const body = await response.json();
  if (!response.ok) throw new Error(body.error || "Could not complete the request.");
  return body;
}

async function getReport(source) {
  return source.csv === null ? api("/api/workspace") : api("/api/reconcile", {csv: source.csv});
}

function render(newReport) {
  report = newReport;
  const {counts, totals} = report;
  byId("statement-name").textContent = statement.name;
  byId("review-count").textContent = totals.review ? count(totals.review, "payment to review", "payments to review") : "No payments to review";
  byId("match-count").textContent = count(counts.matched, "confirmed match", "confirmed matches");
  byId("ledger-total").textContent = money(totals.ledger_minor);
  byId("ledger-detail").textContent = count(totals.captures, "capture") + " · " + money(totals.unresolved_ledger_minor) + " unresolved";
  byId("statement-total").textContent = money(totals.statement_gross_minor);
  byId("statement-detail").textContent = count(totals.statement_lines, "line") + " · includes duplicate amounts";
  byId("matched-total").textContent = money(totals.matched_minor);
  byId("matched-detail").textContent = count(counts.matched, "payment reference");
  byId("distribution").replaceChildren(...[
    ["review", totals.review],
    ["matched", counts.matched],
  ].filter(([, quantity]) => quantity > 0).map(([status, quantity]) => {
    const segment = node("span");
    segment.style.flexGrow = quantity;
    segment.dataset.status = status;
    return segment;
  }));
  byId("results").hidden = false;
  renderRows();
}

function displayStatus(element, status) {
  element.dataset.status = status;
  element.textContent = labels[status];
}

function detailText(row) {
  switch (row.status) {
    case "duplicate_statement":
      return row.duplicate_ids.length
        ? "The statement repeats " + row.duplicate_ids.join(", ") + ". Verify the original export before matching these lines."
        : "More than one settlement line uses this payment reference. Verify which line belongs to the capture.";
    case "amount_mismatch": {
      const change = row.statement_minor - row.ledger_minor;
      return "The statement is " + money(Math.abs(change)) + (change < 0 ? " lower" : " higher") + " than the ledger.";
    }
    case "missing_statement":
      return "This capture has no matching settlement line. Check the statement period and payment reference.";
    case "missing_ledger":
      return "The statement has a line for this payment. The local journal has no capture with that reference.";
    default:
      return "One statement line agrees with the ledger on payment reference and amount.";
  }
}

function inspect(row) {
  selected = row?.payment_ref;
  byId("inspector").hidden = !row;
  if (!row) return;
  for (const entry of byId("payment-rows").rows) {
    const isSelected = entry.dataset.reference === selected;
    entry.dataset.selected = String(isSelected);
    entry.querySelector("button").setAttribute("aria-pressed", String(isSelected));
  }
  byId("detail-title").textContent = row.payment_ref;
  displayStatus(byId("detail-status"), row.status);
  byId("detail-copy").textContent = detailText(row);
  byId("detail-lines").replaceChildren(...row.statement_lines.map(line =>
    node("li", line.id + " · " + money(line.amount_minor))
  ));
}

function renderRows() {
  for (const button of filters) {
    button.setAttribute("aria-pressed", String(button.dataset.filter === activeFilter));
  }
  const rows = report.rows.filter(row => activeFilter === "all" ||
    (activeFilter === "matched" ? row.status === "matched" : row.status !== "matched"));
  const totalPages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  page = Math.min(page, totalPages - 1);
  const visible = rows.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);
  byId("payment-rows").replaceChildren(...visible.map(row => {
    const tr = node("tr");
    tr.dataset.reference = row.payment_ref;
    const reference = node("th");
    reference.scope = "row";
    const action = node("button", row.payment_ref, "ref");
    action.type = "button";
    action.setAttribute("aria-controls", "inspector");
    action.addEventListener("click", () => inspect(row));
    reference.append(action);
    const state = node("td");
    const pill = node("span", "", "pill");
    displayStatus(pill, row.status);
    state.append(pill);
    tr.append(reference, node("td", money(row.ledger_minor)), node("td", money(row.statement_minor)), state);
    return tr;
  }));
  byId("empty").hidden = visible.length > 0;
  byId("paging").hidden = totalPages === 1;
  byId("page-label").textContent = "Page " + (page + 1) + " of " + totalPages;
  byId("previous-page").disabled = page === 0;
  byId("next-page").disabled = page + 1 === totalPages;
  inspect(visible.find(row => row.payment_ref === selected) || visible[0]);
}

function minorUnits(value) {
  const match = /^([0-9]{1,8})(?:\.([0-9]{1,2}))?$/.exec(value);
  if (!match) throw new Error("Enter rupees with up to two decimal places.");
  const amount = Number(match[1]) * 100 + Number((match[2] || "0").padEnd(2, "0"));
  if (amount < 1 || amount > MAX_AMOUNT_MINOR) throw new Error("Amount must be from ₹0.01 to ₹1,00,00,000.");
  return amount;
}

function showPosting(result) {
  const {capture, status} = result;
  byId("journal-id").textContent = "#" + capture.id;
  const postings = [
    ["Debit · " + capture.debit_account, capture.amount_minor],
    ["Credit · " + capture.credit_account, capture.amount_minor],
  ];
  byId("posting-lines").replaceChildren(...postings.map(([name, amount]) => {
    const line = node("div");
    line.append(node("dt", name), node("dd", money(amount)));
    return line;
  }));
  byId("postings").hidden = false;
  return status === "posted"
    ? "Recorded " + capture.payment_ref + " as one journal entry."
    : "Replay returned the original entry. No new posting was added.";
}

async function capture(event) {
  event.preventDefault();
  if (busy) return;
  setBusy(true);
  byId("postings").hidden = true;
  message("capture-status", "Recording the local capture…", "busy");
  try {
    const result = await api("/api/capture", {
      payment_ref: byId("reference").value,
      idempotency_key: byId("retry-key").value,
      amount_minor: minorUnits(byId("amount").value),
    });
    const confirmation = showPosting(result);
    try {
      const refreshed = await getReport(statement);
      selected = result.capture.payment_ref;
      activeFilter = "all";
      page = Math.floor(Math.max(0, refreshed.rows.findIndex(row => row.payment_ref === selected)) / PAGE_SIZE);
      render(refreshed);
      message("capture-status", confirmation, "success");
    } catch {
      message("capture-status", confirmation + " Submit the same draft to refresh the comparison.", "error");
    }
  } catch (error) {
    message("capture-status", error.message, "error");
  } finally {
    setBusy(false);
  }
}

async function applyStatement(file) {
  if (busy) return;
  setBusy(true);
  message("import-status", "Reading the statement…", "busy");
  try {
    let source = {name: "Synthetic processor statement", csv: null};
    if (file) {
      if (file.size > 131072) throw new Error("Choose a UTF-8 CSV of at most 128 KiB.");
      const bytes = await file.arrayBuffer();
      let csv;
      try {
        csv = new TextDecoder("utf-8", {fatal: true}).decode(bytes);
      } catch {
        throw new Error("Save the CSV as UTF-8 and choose it again.");
      }
      source = {name: file.name, csv};
    }
    const compared = await getReport(source);
    statement = source;
    activeFilter = "all";
    page = 0;
    selected = undefined;
    render(compared);
    if (!file) byId("statement-file").value = "";
    message("import-status", "Compared " + count(compared.totals.statement_lines, "statement line") + ".", "ready");
  } catch (error) {
    message("import-status", error.message + " The previous comparison is still shown.", "error");
  } finally {
    setBusy(false);
  }
}

for (const button of filters) {
  button.addEventListener("click", () => {
    activeFilter = button.dataset.filter;
    page = 0;
    renderRows();
  });
}
byId("previous-page").addEventListener("click", () => { page -= 1; renderRows(); });
byId("next-page").addEventListener("click", () => { page += 1; renderRows(); });
byId("capture-form").addEventListener("submit", capture);
byId("statement-form").addEventListener("submit", event => {
  event.preventDefault();
  applyStatement(byId("statement-file").files[0]);
});
byId("use-sample").addEventListener("click", () => applyStatement());
getReport(statement).then(data => {
  render(data);
  message("status", "", "ready");
}).catch(error => {
  message("status", error.message, "error");
});
