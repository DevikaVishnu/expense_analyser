const FULL_MONTH_NAMES = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];

// The category taxonomy (groups, kinds, legacy names), loaded once from
// GET /api/taxonomy so the dashboard never keeps its own copy.
let taxonomy = { groups: [], group_of: {}, kind_of: {} };
let groupNames = new Set();

function groupOf(category) {
  return (category && taxonomy.group_of[category]) || null;
}

// Uncategorized and user-created categories count as regular spending.
function kindOf(category) {
  return (category && taxonomy.kind_of[category]) || "spending";
}

// One icon per taxonomy group. Okabe-Ito colorblind-safe palette (black
// swapped for slate, which stays visible in dark mode); with
// 15 groups colors repeat, so color is decorative, never load-bearing —
// the icon shape and the name text both identify the group.
const ICONS = {
  "Groceries": { color: "#56B4E9", shape: '<rect x="4" y="9" width="16" height="9" rx="1"/><line x1="4" y1="9" x2="8" y2="3"/><line x1="20" y1="9" x2="16" y2="3"/><line x1="4" y1="13" x2="20" y2="13"/>' },
  "Dining": { color: "#E69F00", shape: '<rect x="5" y="4" width="10" height="9" rx="2"/><path d="M15 7h2a2 2 0 1 1 0 4h-2"/><line x1="5" y1="16" x2="15" y2="16"/>' },
  "Transportation": { color: "#009E73", shape: '<rect x="3" y="10" width="18" height="6" rx="2"/><circle cx="7.5" cy="18" r="1.6"/><circle cx="16.5" cy="18" r="1.6"/>' },
  "Travel": { color: "#0072B2", shape: '<path d="M3 13l18-7-6 15-3-6z"/><line x1="12" y1="15" x2="21" y2="6"/>' },
  "Shopping": { color: "#F0E442", shape: '<rect x="6" y="8" width="12" height="12" rx="1"/><path d="M9 8V6a3 3 0 0 1 6 0v2"/>' },
  "Housing": { color: "#CC79A7", shape: '<path d="M4 11l8-7 8 7"/><rect x="6" y="11" width="12" height="9"/><rect x="10" y="14" width="4" height="6"/>' },
  "Bills & Utilities": { color: "#56B4E9", shape: '<rect x="6" y="3" width="12" height="18" rx="1"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="9" y1="12" x2="15" y2="12"/><line x1="9" y1="16" x2="13" y2="16"/>' },
  "Health & Wellness": { color: "#0072B2", shape: '<circle cx="12" cy="12" r="9"/><line x1="12" y1="8" x2="12" y2="16"/><line x1="8" y1="12" x2="16" y2="12"/>' },
  "Personal Care": { color: "#CC79A7", shape: '<circle cx="7" cy="17" r="2.5"/><circle cx="17" cy="17" r="2.5"/><line x1="8.8" y1="15.2" x2="18" y2="4"/><line x1="15.2" y1="15.2" x2="6" y2="4"/>' },
  "Entertainment": { color: "#E69F00", shape: '<path d="M4 7h16v3a2 2 0 0 0 0 4v3H4v-3a2 2 0 0 0 0-4z"/><line x1="10" y1="7" x2="10" y2="17"/>' },
  "Education": { color: "#009E73", shape: '<path d="M3 9l9-4 9 4-9 4z"/><path d="M7 11v5c3 2 7 2 10 0v-5"/>' },
  "Gifts & Donations": { color: "#D55E00", shape: '<rect x="4" y="9" width="16" height="11" rx="1"/><line x1="12" y1="9" x2="12" y2="20"/><line x1="4" y1="13" x2="20" y2="13"/><path d="M12 9c-2-4-6-3-5 0M12 9c2-4 6-3 5 0"/>' },
  "Family & Pets": { color: "#F0E442", shape: '<circle cx="12" cy="15" r="4"/><circle cx="6" cy="9" r="1.8"/><circle cx="10" cy="6" r="1.8"/><circle cx="14" cy="6" r="1.8"/><circle cx="18" cy="9" r="1.8"/>' },
  "Fees & Finance": { color: "#7E7EC8", shape: '<rect x="3" y="6" width="18" height="12" rx="2"/><line x1="3" y1="10" x2="21" y2="10"/><line x1="6" y1="15" x2="10" y2="15"/>' },
  "Other": { color: "#D55E00", shape: '<circle cx="6" cy="12" r="1.4"/><circle cx="12" cy="12" r="1.4"/><circle cx="18" cy="12" r="1.4"/>' },
};
const FALLBACK_ICON = { color: "#8898aa", shape: '<rect x="5" y="4" width="14" height="16" rx="2"/><circle cx="9" cy="9" r="1.3"/>' };

function iconSvg(shape) {
  return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${shape}</svg>`;
}

// shape strings above are static constants written by us, never user
// data — safe to set via innerHTML. Everything derived from parsed
// statements or typed-in categories (description, category name) goes
// through textContent instead, never string-interpolated into markup.
function makeBadge(category, className) {
  const isTrip = typeof category === "string" && category.startsWith("Trip: ");
  const icon = ICONS[category] || ICONS[groupOf(category)] || (isTrip && ICONS.Travel) || FALLBACK_ICON;
  const badge = document.createElement("span");
  badge.className = className;
  badge.style.background = icon.color + "22";
  badge.style.color = icon.color;
  badge.innerHTML = iconSvg(icon.shape);
  badge.setAttribute("aria-hidden", "true");
  return badge;
}

// Magnitude only — for aggregate totals (KPI tiles, category bars),
// where "how much did I spend" should read as a plain positive number.
function formatMoney(cents) {
  return "$" + (Math.abs(cents) / 100).toFixed(2).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}

// Sign preserved — for individual transactions, where a credit/refund
// (positive) must stay visually distinct from a charge (negative). An
// aggregate category total can legitimately net out small even when the
// underlying transactions are large in both directions (a refund can
// outweigh the original charge) — this is what makes that visible.
function formatSignedMoney(cents) {
  const sign = cents < 0 ? "-" : "+";
  return sign + "$" + (Math.abs(cents) / 100).toFixed(2).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}

function formatMonthFull(monthStr) {
  const [year, month] = monthStr.split("-");
  return `${FULL_MONTH_NAMES[parseInt(month, 10) - 1]} ${year}`;
}

async function fetchJSON(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${url} failed: ${res.status}`);
  return res.json();
}

async function patchJSON(url, body) {
  const res = await fetch(url, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`${url} failed: ${res.status}`);
  return res.json();
}

async function postJSON(url, body) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = `${url} failed: ${res.status}`;
    try {
      const data = await res.json();
      if (typeof data.detail === "string") detail = data.detail;
    } catch (_) {
      // not JSON — keep the generic message
    }
    throw new Error(detail);
  }
  return res.json();
}

let allMonths = [];
let allCategories = [];
let monthCategories = [];
let monthTransactions = [];
let activeMonth = null;
let activeCategory = null;
let reviewGroups = [];
let inReview = false;
let allTrips = [];
let activeTripId = null;
let tripProposal = [];

let toastTimer;
function showToast(msg) {
  const toast = document.getElementById("toast");
  document.getElementById("toast-msg").textContent = msg;
  toast.classList.add("vis");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.classList.remove("vis"), 2400);
}

function renderSidebar() {
  const container = document.getElementById("sidebar-months");
  container.textContent = "";
  const sorted = [...allMonths].sort((a, b) => b.month.localeCompare(a.month));
  sorted.forEach((m) => {
    const item = document.createElement("div");
    const onDashboard = document.getElementById("dashboard").style.display !== "none";
    item.className = "s-item" + (onDashboard && m.month === activeMonth ? " on" : "");
    item.textContent = formatMonthFull(m.month);
    item.addEventListener("click", () => selectMonth(m.month));
    container.appendChild(item);
  });
}

function renderKpis() {
  const idx = allMonths.findIndex((m) => m.month === activeMonth);
  const cur = allMonths[idx];

  document.getElementById("k-spend").textContent = formatMoney(cur.expenditure);

  const deltaEl = document.getElementById("k-delta");
  deltaEl.textContent = "";
  if (idx > 0 && Math.abs(allMonths[idx - 1].expenditure) > 0) {
    const prevMag = Math.abs(allMonths[idx - 1].expenditure);
    const curMag = Math.abs(cur.expenditure);
    const pct = Math.round(((curMag - prevMag) / prevMag) * 100);
    const span = document.createElement("span");
    span.className = pct >= 0 ? "up" : "down";
    span.textContent = (pct >= 0 ? "▲ " : "▼ ") + Math.abs(pct) + "%";
    deltaEl.appendChild(span);
    deltaEl.appendChild(document.createTextNode(" vs prior month"));
  } else {
    deltaEl.textContent = "First month tracked";
  }

  // Large one-off payments (university payments, trips): always visible
  // in their own tile, never mixed into Total spend or the comparison.
  const separateEntries = Object.entries(cur.separate_totals || {});
  const separateTotal = separateEntries.reduce((sum, [, total]) => sum + total, 0);
  document.getElementById("k-sep").textContent = formatMoney(separateTotal);
  const sepSub = document.getElementById("k-sep-sub");
  sepSub.textContent = "";
  if (separateEntries.length === 0) {
    sepSub.textContent = "nothing this month";
  } else {
    separateEntries.forEach(([label, total]) => {
      const line = document.createElement("div");
      line.className = "mono";
      line.textContent = `${label.replace(/^Trip: /, "Trip · ")} ${formatMoney(total)}`;
      sepSub.appendChild(line);
    });
  }

  document.getElementById("k-tx").textContent = regularTransactions().length;

  if (monthCategories.length > 0) {
    const top = monthCategories.reduce((a, b) => (Math.abs(a.total) > Math.abs(b.total) ? a : b));
    document.getElementById("k-top").textContent = top.category;
    document.getElementById("k-top-a").textContent = formatMoney(top.total);
  } else {
    document.getElementById("k-top").textContent = "—";
    document.getElementById("k-top-a").textContent = "—";
  }
}

function renderCategoryRow(c, max) {
  const row = document.createElement("div");
  row.className = "cat-row" + (c.category === activeCategory ? " on" : "");
  row.setAttribute("role", "row");
  const pct = max > 0 ? Math.round((Math.abs(c.total) / max) * 100) : 0;
  row.setAttribute("aria-label", `${c.category}, ${formatMoney(c.total)}, ${pct}% of the largest category`);

  row.appendChild(makeBadge(c.category, "cat-icon"));

  const name = document.createElement("div");
  name.className = "cat-name";
  name.textContent = c.category;
  row.appendChild(name);

  const barCell = document.createElement("div");
  barCell.className = "bar-cell";
  const track = document.createElement("div");
  track.className = "bar-track";
  track.setAttribute("role", "img");
  track.setAttribute("aria-label", `${pct}% of the largest category`);
  const inner = document.createElement("div");
  inner.className = "bar-inner";
  inner.style.width = pct + "%";
  track.appendChild(inner);
  barCell.appendChild(track);
  const pctLabel = document.createElement("span");
  pctLabel.className = "bar-pct";
  pctLabel.textContent = pct + "%";
  pctLabel.setAttribute("aria-hidden", "true");
  barCell.appendChild(pctLabel);
  row.appendChild(barCell);

  const amt = document.createElement("div");
  amt.className = "cat-amt mono";
  amt.textContent = formatMoney(c.total);
  row.appendChild(amt);

  row.addEventListener("click", () => selectCategory(c.category));
  return row;
}

function renderCategories() {
  const body = document.getElementById("cat-body");
  body.textContent = "";
  if (monthCategories.length === 0) {
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "No transactions.";
    body.appendChild(empty);
    return;
  }
  const max = Math.max(...monthCategories.map((c) => Math.abs(c.total)));
  monthCategories.forEach((c) => body.appendChild(renderCategoryRow(c, max)));
  renderSeparateSpending(body);
}

// Tuition, taxes and trips are real spending but left out of the regular total
// and the chart above, so one big payment doesn't swamp everything else.
// They're listed here so they're still easy to find. Card payments and
// cash withdrawals follow under their own heading: money that left the
// account, but whose purchases checking statements don't itemize.
function renderSeparateSpending(body) {
  const month = allMonths.find((m) => m.month === activeMonth);
  renderOffTotalSection(body, "Not in your regular spending", Object.entries((month && month.separate_totals) || {}));
  renderOffTotalSection(
    body,
    "Cash outflows · card payments and cash, purchases not itemized",
    Object.entries((month && month.outflow_totals) || {}),
  );
}

function renderOffTotalSection(body, title, entries) {
  if (entries.length === 0) return;

  const header = document.createElement("div");
  header.className = "sep-head";
  header.textContent = title;
  body.appendChild(header);

  const max = Math.max(...entries.map(([, total]) => Math.abs(total)));
  entries.forEach(([label, total]) => {
    const row = renderCategoryRow({ category: label, total }, max).cloneNode(true);
    row.classList.remove("on");
    const tripName = label.startsWith("Trip: ") ? label.slice(6) : null;
    row.addEventListener("click", () => {
      if (tripName) {
        const trip = allTrips.find((t) => t.name === tripName);
        if (trip) showTrip(trip.id);
      } else {
        selectCategory(label);
      }
    });
    body.appendChild(row);
  });
}

// Month views show regular spending; trip transactions live on their trip.
function regularTransactions() {
  return monthTransactions.filter((t) => t.trip_id == null);
}

// A group row (Dining) lists its regular-spending categories, legacy
// names included (Eat Out sits in Dining); a kept-separate or outflow
// row (Tuition & Fees, Cash Withdrawal) lists that category alone.
function transactionsForCategory(category) {
  const rows = regularTransactions();
  if (groupNames.has(category)) {
    return rows.filter((t) => groupOf(t.category) === category && kindOf(t.category) === "spending");
  }
  if (category === "Uncategorized") return rows.filter((t) => !t.category);
  return rows.filter((t) => t.category === category);
}

// Categories a transaction can be reassigned to: the taxonomy plus any
// category the user created (GET /api/categories), minus the current value.
function categoryOptions(current) {
  const set = new Set(allCategories);
  set.delete(current);
  return [...set].sort();
}

function closeAllDropdowns() {
  document.querySelectorAll(".dd.vis").forEach((el) => el.classList.remove("vis"));
}

// Places a .dd (position: fixed) next to its anchor: below it, or above
// when there's more room there, capped to the space available so long
// lists scroll instead of running off screen.
function openDropdown(dd, anchor) {
  const GAP = 4;
  const MARGIN = 8;
  const rect = anchor.getBoundingClientRect();
  dd.style.top = dd.style.bottom = dd.style.maxHeight = "";
  dd.style.left = `${rect.left}px`;
  dd.classList.add("vis");

  const spaceBelow = window.innerHeight - rect.bottom - GAP - MARGIN;
  const spaceAbove = rect.top - GAP - MARGIN;
  const openUp = dd.scrollHeight > spaceBelow && spaceAbove > spaceBelow;
  if (openUp) {
    dd.style.bottom = `${window.innerHeight - rect.top + GAP}px`;
    dd.style.maxHeight = `${spaceAbove}px`;
  } else {
    dd.style.top = `${rect.bottom + GAP}px`;
    dd.style.maxHeight = `${spaceBelow}px`;
  }

  const overflowRight = dd.getBoundingClientRect().right - (window.innerWidth - MARGIN);
  if (overflowRight > 0) dd.style.left = `${Math.max(MARGIN, rect.left - overflowRight)}px`;
}

function makeCategoryPill(txn) {
  const wrap = document.createElement("div");
  wrap.style.position = "relative";

  const label = txn.category || "Uncategorized";

  const isSuggested = txn.category_status === "suggested";
  const pill = document.createElement("span");
  pill.className = "pill" + (isSuggested ? " suggested" : "");
  pill.setAttribute("role", "button");
  pill.setAttribute("tabindex", "0");
  if (isSuggested) {
    pill.title = "Suggested, not yet confirmed. Pick a category to confirm it, or use Needs review.";
    pill.setAttribute("aria-label", `${label}, suggested, not yet confirmed`);
  }
  pill.appendChild(makeBadge(label, "pill-badge"));
  const text = document.createElement("span");
  text.textContent = label;
  pill.appendChild(text);
  const chevron = document.createElement("span");
  chevron.textContent = "⌄";
  chevron.setAttribute("aria-hidden", "true");
  chevron.style.fontSize = "10px";
  pill.appendChild(chevron);

  const dd = document.createElement("div");
  dd.className = "dd";
  categoryOptions(txn.category).forEach((opt) => {
    const optEl = document.createElement("div");
    optEl.className = "dd-opt";
    optEl.appendChild(makeBadge(opt, "pill-badge"));
    const optText = document.createElement("span");
    optText.textContent = opt;
    optEl.appendChild(optText);
    optEl.addEventListener("click", (e) => {
      e.stopPropagation();
      reassign(txn, opt);
    });
    dd.appendChild(optEl);
  });

  pill.addEventListener("click", (e) => {
    e.stopPropagation();
    const wasOpen = dd.classList.contains("vis");
    closeAllDropdowns();
    if (!wasOpen) openDropdown(dd, pill);
  });

  wrap.appendChild(pill);
  wrap.appendChild(dd);
  return wrap;
}

function renderTransactions(rows) {
  const body = document.getElementById("tx-body");
  body.textContent = "";

  if (rows.length === 0) {
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "No transactions.";
    body.appendChild(empty);
    return;
  }

  const table = document.createElement("table");
  const thead = document.createElement("thead");
  const headRow = document.createElement("tr");
  ["Date", "Description", "Category", "Amount"].forEach((text) => {
    const th = document.createElement("th");
    th.textContent = text;
    if (text === "Amount") th.style.textAlign = "right";
    headRow.appendChild(th);
  });
  thead.appendChild(headRow);
  table.appendChild(thead);

  const tbody = document.createElement("tbody");
  rows.forEach((t) => {
    const tr = document.createElement("tr");

    const dateTd = document.createElement("td");
    dateTd.className = "mono";
    dateTd.style.color = "var(--text3)";
    dateTd.textContent = t.transaction_date;
    tr.appendChild(dateTd);

    const descTd = document.createElement("td");
    descTd.className = "desc";
    descTd.textContent = t.description;
    tr.appendChild(descTd);

    const catTd = document.createElement("td");
    catTd.style.position = "relative";
    catTd.appendChild(makeCategoryPill(t));
    tr.appendChild(catTd);

    const amtTd = document.createElement("td");
    amtTd.className = "amount mono";
    amtTd.textContent = formatSignedMoney(t.amount);
    if (t.amount >= 0) amtTd.style.color = "var(--good)";
    tr.appendChild(amtTd);

    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
  body.appendChild(table);
}

// Signed + colored like formatSignedMoney's rationale: a group's members
// can individually net positive (a refund outweighing its charge) even
// though the group itself reads as routine spend — this is exactly the
// number that explains a group total that "doesn't add up" against the
// raw transaction list below it.
function renderSubgroupBreakdown(members) {
  const body = document.getElementById("subgroup-body");
  body.textContent = "";
  if (members.length === 0) {
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "No transactions.";
    body.appendChild(empty);
    return;
  }
  const max = Math.max(...members.map((m) => Math.abs(m.total)));
  members.forEach((m) => {
    const row = document.createElement("div");
    row.className = "cat-row";
    row.style.cursor = "default";
    row.appendChild(makeBadge(m.category, "cat-icon"));

    const name = document.createElement("div");
    name.className = "cat-name";
    name.textContent = m.category;
    row.appendChild(name);

    const barCell = document.createElement("div");
    barCell.className = "bar-cell";
    const track = document.createElement("div");
    track.className = "bar-track";
    const inner = document.createElement("div");
    inner.className = "bar-inner";
    const pct = max > 0 ? Math.round((Math.abs(m.total) / max) * 100) : 0;
    inner.style.width = pct + "%";
    track.appendChild(inner);
    barCell.appendChild(track);
    const pctLabel = document.createElement("span");
    pctLabel.className = "bar-pct";
    pctLabel.textContent = pct + "%";
    barCell.appendChild(pctLabel);
    row.appendChild(barCell);

    const amt = document.createElement("div");
    amt.className = "cat-amt mono";
    amt.textContent = formatSignedMoney(m.total);
    if (m.total >= 0) amt.style.color = "var(--good)";
    row.appendChild(amt);

    body.appendChild(row);
  });
}

async function selectCategory(category) {
  activeCategory = category;
  renderCategories();

  // A group expands into its categories, when it has more than one this month.
  const subgroupCard = document.getElementById("subgroup-card");
  const memberTotals = groupNames.has(category)
    ? await fetchJSON(`/api/months/${activeMonth}/categories/${encodeURIComponent(category)}`)
    : [];
  if (memberTotals.length > 1) {
    document.getElementById("subgroup-title").textContent = `${category} breakdown`;
    renderSubgroupBreakdown(memberTotals);
    subgroupCard.style.display = "block";
  } else {
    subgroupCard.style.display = "none";
  }

  document.getElementById("tx-title").textContent = `${category} — transactions`;
  document.getElementById("tx-card").style.display = "block";
  renderTransactions(transactionsForCategory(category));
  document.getElementById("tx-card").scrollIntoView({ behavior: "smooth", block: "nearest" });
}

async function reassign(txn, newCategory) {
  closeAllDropdowns();
  try {
    await patchJSON(`/api/transactions/${txn.id}`, { category: newCategory });
  } catch (err) {
    showToast("Couldn't update — try again");
    return;
  }
  showToast(`Moved "${txn.description}" to ${newCategory}`);

  const [categories, transactions] = await Promise.all([
    fetchJSON(`/api/months/${activeMonth}/categories`),
    fetchJSON(`/api/months/${activeMonth}/transactions`),
  ]);
  monthCategories = categories;
  monthTransactions = transactions;
  renderKpis();
  renderCategories();
  if (activeCategory) renderTransactions(transactionsForCategory(activeCategory));
  loadReview();
}

// ---- Needs review ----

function reviewTransactionCount() {
  return reviewGroups.reduce((n, g) => n + g.transactions.length, 0);
}

function renderReviewCount() {
  const el = document.getElementById("review-count");
  const n = reviewTransactionCount();
  el.textContent = n;
  el.classList.toggle("has-items", n > 0);
}

async function loadReview() {
  reviewGroups = await fetchJSON("/api/review");
  renderReviewCount();
  if (inReview) renderReview();
}

const VIEWS = { dashboard: "dashboard", review: "review-card", tripNew: "trip-new-card", trip: "trip-card" };

function setView(view) {
  Object.entries(VIEWS).forEach(([name, id]) => {
    document.getElementById(id).style.display = name === view ? "block" : "none";
  });
  inReview = view === "review";
  if (view !== "trip") activeTripId = null;
  document.getElementById("review-nav").classList.toggle("on", view === "review");
  document.getElementById("new-trip-nav").classList.toggle("on", view === "tripNew");
  renderSidebar();
  renderTripsSidebar();
}

function showDashboardView() {
  setView("dashboard");
}

async function showReview() {
  setView("review");
  await loadReview();
}

function renderReviewSummary() {
  const summary = document.getElementById("review-summary");
  const suggestedCount = reviewGroups.filter((g) => g.suggestion).length;
  if (reviewGroups.length === 0) {
    summary.textContent = "";
  } else {
    summary.textContent =
      `${reviewTransactionCount()} transaction(s) from ${reviewGroups.length} merchant(s). ` +
      "Suggested categories already count in your totals; confirming saves them as rules for next time.";
  }
  const btn = document.getElementById("confirm-all-btn");
  btn.style.display = suggestedCount > 0 ? "" : "none";
  btn.textContent = `Confirm all ${suggestedCount} suggestion${suggestedCount === 1 ? "" : "s"}`;
  renderReviewCount();
}

function renderReview() {
  const body = document.getElementById("review-body");
  body.textContent = "";
  renderReviewSummary();
  if (reviewGroups.length === 0) {
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "All caught up. Nothing is waiting for review.";
    body.appendChild(empty);
    return;
  }
  reviewGroups.forEach((group) => body.appendChild(renderReviewRow(group)));
}

const NEW_CATEGORY = "__new__";

function makeCategorySelect(group, onChange) {
  const select = document.createElement("select");
  select.className = "rv-select";
  select.setAttribute("aria-label", `Category for ${group.label}`);

  const placeholder = document.createElement("option");
  placeholder.value = "";
  placeholder.textContent = "Choose a category…";
  select.appendChild(placeholder);

  const options = categoryOptions(null);
  if (group.suggestion && !options.includes(group.suggestion.category)) options.push(group.suggestion.category);
  options.sort().forEach((name) => {
    const opt = document.createElement("option");
    opt.value = name;
    opt.textContent = name;
    select.appendChild(opt);
  });

  const addNew = document.createElement("option");
  addNew.value = NEW_CATEGORY;
  addNew.textContent = "+ New category…";
  select.appendChild(addNew);

  select.value = group.suggestion ? group.suggestion.category : "";
  let previous = select.value;

  select.addEventListener("change", () => {
    if (select.value === NEW_CATEGORY) {
      const name = (window.prompt("Name for the new category:") || "").trim();
      if (name) {
        const opt = document.createElement("option");
        opt.value = name;
        opt.textContent = name;
        select.insertBefore(opt, addNew);
        select.value = name;
      } else {
        select.value = previous;
      }
    }
    previous = select.value;
    onChange();
  });
  return select;
}

function renderReviewRow(group) {
  const row = document.createElement("div");
  row.className = "rv-row";

  const info = document.createElement("div");
  const merchant = document.createElement("div");
  merchant.className = "rv-merchant";
  merchant.textContent = group.label;
  info.appendChild(merchant);

  const n = group.transactions.length;
  const meta = document.createElement("div");
  meta.className = "rv-meta mono";
  meta.textContent = `${n} transaction${n === 1 ? "" : "s"} · ${formatSignedMoney(group.total)}`;
  info.appendChild(meta);

  group.transactions.slice(0, 2).forEach((t) => {
    const sample = document.createElement("div");
    sample.className = "rv-sample mono";
    sample.textContent = `${t.transaction_date}  ${formatSignedMoney(t.amount)}  ${t.description}`;
    sample.title = t.description;
    info.appendChild(sample);
  });
  if (n > 2) {
    const more = document.createElement("div");
    more.className = "rv-sample";
    more.textContent = `+ ${n - 2} more`;
    info.appendChild(more);
  }

  if (group.suggestion) {
    const reason = document.createElement("div");
    reason.className = "rv-reason";
    if (group.suggestion.confidence !== "high") {
      const unsure = document.createElement("span");
      unsure.className = "unsure";
      unsure.textContent = "Worth a check: ";
      reason.appendChild(unsure);
    }
    reason.appendChild(document.createTextNode(`suggested because ${group.suggestion.reason}`));
    info.appendChild(reason);
  }
  row.appendChild(info);

  const confirmBtn = document.createElement("button");
  confirmBtn.type = "button";
  confirmBtn.className = "btn";
  confirmBtn.textContent = "Confirm";

  const select = makeCategorySelect(group, () => {
    confirmBtn.disabled = !select.value;
    confirmBtn.setAttribute("aria-label", `Confirm ${group.label} as ${select.value || "nothing yet"}`);
  });
  group.select = select;
  confirmBtn.disabled = !select.value;
  confirmBtn.setAttribute("aria-label", `Confirm ${group.label} as ${select.value || "nothing yet"}`);
  confirmBtn.addEventListener("click", () => confirmGroups([group]));

  row.appendChild(select);
  row.appendChild(confirmBtn);
  group.row = row;
  return row;
}

async function confirmGroups(groups) {
  const decisions = groups
    .filter((g) => g.select && g.select.value)
    .map((g) => ({ transaction_ids: g.transactions.map((t) => t.id), category: g.select.value }));
  if (decisions.length === 0) return;

  try {
    const result = await postJSON("/api/review/confirm", { decisions });
    showToast(
      groups.length === 1
        ? `Confirmed ${groups[0].label} as ${decisions[0].category}`
        : `Confirmed ${result.confirmed} transaction(s)`
    );
  } catch (err) {
    showToast(`Couldn't confirm: ${err.message}`);
    return;
  }

  // Remove confirmed rows in place, so choices made in other rows survive.
  const done = new Set(groups.filter((g) => g.select && g.select.value));
  done.forEach((g) => g.row && g.row.remove());
  reviewGroups = reviewGroups.filter((g) => !done.has(g));
  if (reviewGroups.length === 0) renderReview();
  else renderReviewSummary();

  [allMonths, allCategories] = await Promise.all([fetchJSON("/api/months"), fetchJSON("/api/categories")]);
  renderSidebar();
}

// ---- Trips ----

async function loadTrips() {
  allTrips = await fetchJSON("/api/trips");
  renderTripsSidebar();
}

function renderTripsSidebar() {
  const container = document.getElementById("sidebar-trips");
  container.textContent = "";
  allTrips.forEach((trip) => {
    const item = document.createElement("div");
    item.className = "s-item" + (trip.id === activeTripId ? " on" : "");
    item.setAttribute("role", "button");
    item.setAttribute("tabindex", "0");
    item.textContent = trip.name;
    item.addEventListener("click", () => showTrip(trip.id));
    item.addEventListener("keydown", (e) => {
      if (e.key === "Enter") showTrip(trip.id);
    });
    container.appendChild(item);
  });
}

function formatDateRange(start, end) {
  return `${start} to ${end}`;
}

function showNewTrip() {
  setView("tripNew");
  tripProposal = [];
  document.getElementById("trip-proposal").textContent = "";
  document.getElementById("trip-save").style.display = "none";
  document.getElementById("trip-name").focus();
}

async function findTripTransactions(e) {
  e.preventDefault();
  const start = document.getElementById("trip-start").value;
  const end = document.getElementById("trip-end").value;
  try {
    tripProposal = await fetchJSON(`/api/trips/proposal?start=${start}&end=${end}`);
  } catch (err) {
    showToast("Check the dates: the trip can't end before it starts.");
    return;
  }
  renderTripProposal();
}

function renderTripProposal() {
  const body = document.getElementById("trip-proposal");
  body.textContent = "";
  if (tripProposal.length === 0) {
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "No transactions were bought between those dates.";
    body.appendChild(empty);
    document.getElementById("trip-save").style.display = "none";
    return;
  }
  const hint = document.createElement("p");
  hint.className = "empty-state";
  hint.textContent =
    "Ticked transactions will move to the trip. Unticked ones stay in regular spending. Dates are when you bought it, which can be days before the charge posted.";
  body.appendChild(hint);

  tripProposal.forEach((c) => {
    const t = c.transaction;
    const row = document.createElement("label");
    row.className = "tp-row" + (c.include ? "" : " off");

    const box = document.createElement("input");
    box.type = "checkbox";
    box.checked = c.include;
    box.addEventListener("change", () => {
      c.include = box.checked;
      row.classList.toggle("off", !box.checked);
      renderTripSelected();
    });
    row.appendChild(box);

    const when = document.createElement("span");
    when.className = "mono";
    when.textContent = c.purchased;
    row.appendChild(when);

    const amt = document.createElement("span");
    amt.className = "mono";
    amt.style.textAlign = "right";
    amt.textContent = formatSignedMoney(t.amount);
    row.appendChild(amt);

    const desc = document.createElement("span");
    desc.className = "tp-desc";
    desc.textContent = t.description;
    desc.title = t.description;
    row.appendChild(desc);

    const why = document.createElement("span");
    why.className = "tp-reason";
    why.textContent = `${t.category || "Uncategorized"} · ${c.reason}`;
    row.appendChild(why);

    body.appendChild(row);
  });
  document.getElementById("trip-save").style.display = "flex";
  renderTripSelected();
}

function renderTripSelected() {
  const chosen = tripProposal.filter((c) => c.include);
  const total = chosen.reduce((sum, c) => sum + c.transaction.amount, 0);
  document.getElementById("trip-selected").textContent =
    `${chosen.length} of ${tripProposal.length} selected · ${formatMoney(total)}`;
  document.getElementById("trip-save-btn").disabled = chosen.length === 0;
}

async function saveTrip() {
  const name = document.getElementById("trip-name").value.trim();
  if (!name) {
    showToast("Give the trip a name first.");
    document.getElementById("trip-name").focus();
    return;
  }
  const body = {
    name,
    start_date: document.getElementById("trip-start").value,
    end_date: document.getElementById("trip-end").value,
    transaction_ids: tripProposal.filter((c) => c.include).map((c) => c.transaction.id),
  };
  let trip;
  try {
    trip = await postJSON("/api/trips", body);
  } catch (err) {
    showToast(`Couldn't save the trip: ${err.message}`);
    return;
  }
  showToast(`Saved ${trip.name}: ${trip.transaction_count} transactions, ${formatMoney(trip.total)}`);
  allMonths = await fetchJSON("/api/months");
  await loadTrips();
  await showTrip(trip.id);
}

async function showTrip(tripId) {
  setView("trip");
  activeTripId = tripId;
  renderTripsSidebar();
  const trip = await fetchJSON(`/api/trips/${tripId}`);
  document.getElementById("trip-title").textContent = trip.name;
  document.getElementById("trip-meta").textContent =
    `${formatDateRange(trip.start_date, trip.end_date)} · ${trip.transaction_count} transactions · ${formatMoney(trip.total)} · not counted in your regular monthly spending`;

  const cats = document.getElementById("trip-categories");
  cats.textContent = "";
  const max = Math.max(1, ...trip.categories.map((c) => Math.abs(c.total)));
  trip.categories.forEach((c) => {
    // cloneNode drops renderCategoryRow's month-view click handler.
    const row = renderCategoryRow(c, max).cloneNode(true);
    row.style.cursor = "default";
    row.classList.remove("on");
    cats.appendChild(row);
  });

  const body = document.getElementById("trip-transactions");
  body.textContent = "";
  const table = document.createElement("table");
  const thead = document.createElement("thead");
  const headRow = document.createElement("tr");
  ["Date", "Description", "Category", "Amount", ""].forEach((text) => {
    const th = document.createElement("th");
    th.textContent = text;
    if (text === "Amount") th.style.textAlign = "right";
    headRow.appendChild(th);
  });
  thead.appendChild(headRow);
  table.appendChild(thead);
  const tbody = document.createElement("tbody");
  trip.transactions.forEach((t) => {
    const tr = document.createElement("tr");
    [[t.transaction_date, "mono"], [t.description, "desc"], [t.category || "Uncategorized", ""]].forEach(([text, cls]) => {
      const td = document.createElement("td");
      td.className = cls;
      td.textContent = text;
      tr.appendChild(td);
    });
    const amtTd = document.createElement("td");
    amtTd.className = "amount mono";
    amtTd.textContent = formatSignedMoney(t.amount);
    tr.appendChild(amtTd);

    const actionTd = document.createElement("td");
    actionTd.style.textAlign = "right";
    const removeBtn = document.createElement("button");
    removeBtn.type = "button";
    removeBtn.className = "btn";
    removeBtn.textContent = "Remove";
    removeBtn.setAttribute("aria-label", `Move ${t.description} back to regular spending`);
    removeBtn.addEventListener("click", async () => {
      const res = await fetch(`/api/trips/${tripId}/transactions/${t.id}`, { method: "DELETE" });
      if (!res.ok) {
        showToast("Couldn't remove it, try again");
        return;
      }
      showToast(`Moved "${t.description}" back to regular spending`);
      allMonths = await fetchJSON("/api/months");
      await loadTrips();
      await showTrip(tripId);
    });
    actionTd.appendChild(removeBtn);
    tr.appendChild(actionTd);
    tbody.appendChild(tr);
  });
  table.appendChild(tbody);
  body.appendChild(table);
}

async function deleteActiveTrip() {
  const trip = allTrips.find((t) => t.id === activeTripId);
  if (!trip || !window.confirm(`Delete "${trip.name}"? Its transactions go back to regular spending.`)) return;
  const res = await fetch(`/api/trips/${trip.id}`, { method: "DELETE" });
  if (!res.ok) {
    showToast("Couldn't delete the trip, try again");
    return;
  }
  showToast(`Deleted ${trip.name}`);
  allMonths = await fetchJSON("/api/months");
  await loadTrips();
  const latest = [...allMonths].sort((a, b) => b.month.localeCompare(a.month))[0];
  if (latest) await selectMonth(activeMonth || latest.month);
}

// ---- Import ----

async function importStatements() {
  const btn = document.getElementById("import-btn");
  btn.disabled = true;
  btn.textContent = "Importing…";
  try {
    const result = await postJSON("/api/import");
    if (result.added === 0) {
      showToast(
        result.suggested > 0
          ? `No new statements, but suggested a category for ${result.suggested} transaction(s) waiting for review.`
          : "No new transactions found in the statements folder."
      );
    } else {
      showToast(
        `Imported ${result.added} new transaction(s): ${result.from_rules + result.income} categorized from your rules, ` +
          `${result.suggested} suggested. ${result.needs_review} waiting for review.`
      );
    }
    [allMonths, allCategories] = await Promise.all([fetchJSON("/api/months"), fetchJSON("/api/categories")]);
    if ((result.added > 0 || result.suggested > 0) && result.needs_review > 0) {
      await showReview();
    } else {
      await loadReview();
      if (!inReview && allMonths.length > 0) {
        const latest = [...allMonths].sort((a, b) => b.month.localeCompare(a.month))[0];
        await selectMonth(activeMonth || latest.month);
      }
    }
    renderSidebar();
  } catch (err) {
    showToast(`Import failed: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = "Import statements";
  }
}

document.addEventListener("click", closeAllDropdowns);
// A fixed dropdown would stay put while its pill moves, so close it instead.
window.addEventListener("resize", closeAllDropdowns);
document.addEventListener(
  "scroll",
  (e) => {
    if (!(e.target instanceof Element && e.target.closest(".dd"))) closeAllDropdowns();
  },
  true,
);

async function selectMonth(month) {
  activeMonth = month;
  activeCategory = null;
  showDashboardView();
  renderSidebar();
  document.getElementById("tx-card").style.display = "none";
  document.getElementById("subgroup-card").style.display = "none";
  document.getElementById("cat-title").textContent = `Categories — ${formatMonthFull(month)}`;

  const [categories, transactions] = await Promise.all([
    fetchJSON(`/api/months/${month}/categories`),
    fetchJSON(`/api/months/${month}/transactions`),
  ]);
  monthCategories = categories;
  monthTransactions = transactions;
  renderKpis();
  renderCategories();
}

function systemPrefersDark() {
  return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
}

function isDarkActive() {
  if (document.body.classList.contains("dark")) return true;
  if (document.body.classList.contains("light")) return false;
  return systemPrefersDark();
}

function updateDarkModeLabel() {
  document.getElementById("dm-btn").textContent = isDarkActive() ? "Light mode" : "Dark mode";
}

function toggleDarkMode() {
  const goingDark = !isDarkActive();
  document.body.classList.remove("dark", "light");
  document.body.classList.add(goingDark ? "dark" : "light");
  localStorage.setItem("expense-analyser-theme", goingDark ? "dark" : "light");
  updateDarkModeLabel();
}

function initDarkMode() {
  const saved = localStorage.getItem("expense-analyser-theme");
  if (saved === "dark" || saved === "light") document.body.classList.add(saved);
  updateDarkModeLabel();
  document.getElementById("dm-btn").addEventListener("click", toggleDarkMode);
}

async function init() {
  initDarkMode();
  document.getElementById("import-btn").addEventListener("click", importStatements);
  document.getElementById("confirm-all-btn").addEventListener("click", () =>
    confirmGroups(reviewGroups.filter((g) => g.suggestion))
  );
  const reviewNav = document.getElementById("review-nav");
  reviewNav.addEventListener("click", showReview);
  reviewNav.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      showReview();
    }
  });

  document.getElementById("new-trip-nav").addEventListener("click", showNewTrip);
  document.getElementById("trip-form").addEventListener("submit", findTripTransactions);
  document.getElementById("trip-save-btn").addEventListener("click", saveTrip);
  document.getElementById("trip-delete-btn").addEventListener("click", deleteActiveTrip);

  taxonomy = await fetchJSON("/api/taxonomy");
  groupNames = new Set(taxonomy.groups.map((g) => g.name));
  [allMonths, allCategories] = await Promise.all([fetchJSON("/api/months"), fetchJSON("/api/categories")]);
  loadReview();
  loadTrips();
  if (allMonths.length === 0) {
    const empty = document.createElement("p");
    empty.className = "empty-state";
    empty.textContent = "No data yet. Put statement PDFs in the statements folder and click Import statements.";
    document.getElementById("cat-body").appendChild(empty);
    return;
  }
  const latest = [...allMonths].sort((a, b) => b.month.localeCompare(a.month))[0];
  await selectMonth(latest.month);
}

init();
