const state = {
  currency: "INR",
  statuses: ["pending", "processing", "on-hold", "completed", "cancelled", "refunded", "failed"],
  integration: null,
  ai: { mode: "template", model: "" },
  editingId: null,
  toastTimer: 0,
  searchTimer: 0,
};

const views = ["dashboard", "customers", "orders", "followups"];

document.addEventListener("DOMContentLoaded", init);

async function init() {
  bindEvents();

  try {
    await loadMeta();
  } catch (error) {
    document.getElementById("banner-title").textContent =
      "ShopConnect could not reach the server";
    document.getElementById("banner-copy").textContent = error.message;
    return;
  }

  const requested = location.hash.replace("#", "");
  showView(views.includes(requested) ? requested : "dashboard");

  window.addEventListener("hashchange", () => {
    const name = location.hash.replace("#", "");
    showView(views.includes(name) ? name : "dashboard");
  });
}

function bindEvents() {
  document.body.addEventListener("click", (event) => {
    const nav = event.target.closest("[data-nav]");

    if (nav) {
      location.hash = nav.dataset.nav;
      return;
    }

    const action = event.target.closest("[data-action]");
    if (!action) return;

    const id = Number(action.dataset.id);

    if (action.dataset.action === "edit") openCustomerForm(id);
    if (action.dataset.action === "delete") deleteCustomer(id);
    if (action.dataset.action === "view") showCustomerDetail(id);
    if (action.dataset.action === "improve") improveDraft(action);
    if (action.dataset.action === "copy") copyDraft(action);
  });

  document.getElementById("add-customer").addEventListener("click", () => openCustomerForm(null));

  document.getElementById("cancel-customer").addEventListener("click", closeCustomerForm);

  document.getElementById("customer-form").addEventListener("submit", saveCustomer);

  document.getElementById("modal").addEventListener("click", (event) => {
    if (event.target.id === "modal") closeCustomerForm();
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") closeCustomerForm();
  });

  document.getElementById("customer-search").addEventListener("input", () => {
    clearTimeout(state.searchTimer);
    state.searchTimer = setTimeout(loadCustomers, 200);
  });

  document.getElementById("customer-search-form").addEventListener("submit", (event) => {
    event.preventDefault();
    loadCustomers();
  });

  document.getElementById("order-search").addEventListener("input", () => {
    clearTimeout(state.searchTimer);
    state.searchTimer = setTimeout(loadOrders, 200);
  });

  document.getElementById("order-status-filter").addEventListener("change", loadOrders);

  document.getElementById("order-rows").addEventListener("change", (event) => {
    if (event.target.matches("[data-action='status']")) {
      updateStatus(event.target);
    }
  });

  document.getElementById("sync-button").addEventListener("click", syncStore);

  document.getElementById("reset-button").addEventListener("click", resetSampleData);
}

async function loadMeta() {
  const meta = await api("/api/meta");

  // ShopConnect currency changed to Indian Rupees
  state.currency = "INR";

  state.statuses = meta.statuses;
  state.integration = meta.integration;
  state.ai = meta.ai;

  renderBanner();
  renderStatusFilter();
}

function renderBanner() {
  const integration = state.integration;
  const title = document.getElementById("banner-title");
  const copy = document.getElementById("banner-copy");
  const syncButton = document.getElementById("sync-button");

  syncButton.hidden = !integration.woocommerce_configured;

  if (integration.demo_mode) {
    title.textContent = "Demo mode";

    copy.textContent =
      "ShopConnect is using sample customers and orders. Add the store URL, consumer key, and consumer secret in the .env file, then restart and sync.";
  } else {
    title.textContent =
      `WooCommerce credentials loaded for ${integration.store_host}`;

    const last = integration.last_sync;

    copy.textContent = last
      ? `Last successful sync brought in ${countPhrase(last.customers, "customer")} and ${countPhrase(last.orders, "order")} at ${last.at}.`
      : "A sync has not run for this database yet. Use Sync from WooCommerce to import customers and orders.";
  }

  if (state.ai.mode === "openai") {
    copy.textContent += ` Follow-up drafts can be rewritten with ${state.ai.model}.`;
  } else {
    copy.textContent +=
      " Follow-up drafts are written by the built-in assistant.";
  }
}

function renderStatusFilter() {
  const select = document.getElementById("order-status-filter");
  const current = select.value;

  const options = ['<option value="">All statuses</option>'].concat(
    state.statuses.map(
      (status) =>
        `<option value="${esc(status)}">${esc(prettyStatus(status))}</option>`
    )
  );

  select.innerHTML = options.join("");
  select.value = current;
}

async function showView(name) {
  for (const view of views) {
    document.getElementById(`view-${view}`).classList.toggle("active", view === name);

    const button = document.querySelector(`.nav [data-nav="${view}"]`);

    if (button) {
      button.classList.toggle("active", view === name);
    }
  }

  if (location.hash !== `#${name}`) {
    history.replaceState(null, "", `#${name}`);
  }

  try {
    if (name === "dashboard") await loadDashboard();
    if (name === "customers") await loadCustomers();
    if (name === "orders") await loadOrders();
    if (name === "followups") await loadFollowUps();
  } catch (error) {
    toast(error.message, true);
  }
}

async function loadDashboard() {
  const stats = await api("/api/stats");

  document.getElementById("stat-customers").textContent = stats.customers;
  document.getElementById("stat-orders").textContent = stats.orders;
  document.getElementById("stat-pending").textContent = stats.pending;
  document.getElementById("stat-completed").textContent = stats.completed;

  setPendingBadge(stats.pending);

  document.getElementById("recent-orders").innerHTML =
    stats.recent_orders.length
      ? stats.recent_orders.map(recentRow).join("")
      : emptyRow(5, "No orders yet.");

  document.getElementById("pending-list").innerHTML =
    stats.pending_orders.length
      ? stats.pending_orders.map(pendingItem).join("")
      : '<p class="empty">No pending orders.</p>';
}

function recentRow(order) {
  return `<tr>
    <td>#${esc(order.number)}</td>
    <td>${esc(order.customer_name)}</td>
    <td>${esc(formatDate(order.order_date))}</td>
    <td>${statusPill(order.status)}</td>
    <td class="num">${esc(money(order.total))}</td>
  </tr>`;
}

function pendingItem(order) {
  return `<article class="pending-item">
    <div>
      <strong>#${esc(order.number)} · ${esc(order.customer_name)}</strong>
      <div class="muted">${esc(order.summary || "Pending order")} · ${esc(money(order.total))}</div>
    </div>
    <button type="button" class="text-button" data-nav="followups">Draft</button>
  </article>`;
}

async function loadCustomers() {
  const query = document.getElementById("customer-search").value.trim();

  const payload = await api(`/api/customers?q=${encodeURIComponent(query)}`);
  const rows = payload.customers;

  document.getElementById("customer-rows").innerHTML = rows.length
    ? rows.map(customerRow).join("")
    : emptyRow(6, query ? "No customers match that search." : "No customers yet.");

  const detail = document.getElementById("customer-detail");

  if (
    detail.dataset.customerId &&
    !rows.some((row) => String(row.id) === detail.dataset.customerId)
  ) {
    detail.hidden = true;
  }
}

function customerRow(customer) {
  const woo =
    customer.source === "woocommerce"
      ? '<span class="chip">Woo</span>'
      : "";

  return `<tr>
    <td><span class="person">${esc(customer.name)}</span>${woo}</td>
    <td>${esc(customer.email)}</td>
    <td>${esc(customer.phone || "—")}</td>
    <td>${esc(customer.address || "—")}</td>
    <td class="num">${esc(customer.order_count)}</td>
    <td class="row-actions">
      <button type="button" class="btn-small" data-action="view" data-id="${customer.id}">View</button>
      <button type="button" class="btn-small" data-action="edit" data-id="${customer.id}">Edit</button>
      <button type="button" class="btn-small btn-danger" data-action="delete" data-id="${customer.id}">Delete</button>
    </td>
  </tr>`;
}

async function showCustomerDetail(id) {
  const customer = await api(`/api/customers/${id}`);

  const orders = customer.orders.length
    ? customer.orders
        .map(
          (order) => `<tr>
            <td>#${esc(order.number)}</td>
            <td>${esc(formatDate(order.order_date))}</td>
            <td>${esc(order.summary || "—")}</td>
            <td>${statusPill(order.status)}</td>
            <td class="num">${esc(money(order.total))}</td>
          </tr>`
        )
        .join("")
    : emptyRow(5, "This customer has no orders.");

  const detail = document.getElementById("customer-detail");

  detail.hidden = false;
  detail.dataset.customerId = String(customer.id);

  detail.innerHTML = `
    <h2>${esc(customer.name)}</h2>
    <div class="detail-grid">
      <div><span class="muted">Email</span><div>${esc(customer.email)}</div></div>
      <div><span class="muted">Phone</span><div>${esc(customer.phone || "—")}</div></div>
      <div><span class="muted">Address</span><div>${esc(customer.address || "—")}</div></div>
      <div><span class="muted">Source</span><div>${customer.source === "woocommerce" ? "WooCommerce" : "Entered in ShopConnect"}</div></div>
    </div>
    <h3>Orders</h3>
    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th>Order</th>
            <th>Date</th>
            <th>Items</th>
            <th>Status</th>
            <th class="num">Total</th>
          </tr>
        </thead>
        <tbody>${orders}</tbody>
      </table>
    </div>`;

  detail.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function openCustomerForm(id) {
  state.editingId = id;

  const error = document.getElementById("form-error");
  error.hidden = true;
  error.textContent = "";

  document.getElementById("modal-title").textContent =
    id ? "Edit customer" : "Add customer";

  document.getElementById("save-customer").textContent =
    id ? "Save changes" : "Save customer";

  const form = document.getElementById("customer-form");
  form.reset();

  document.getElementById("modal").classList.add("open");

  if (!id) {
    document.getElementById("customer-name").focus();
    return;
  }

  api(`/api/customers/${id}`)
    .then((customer) => {
      document.getElementById("customer-name").value = customer.name;
      document.getElementById("customer-email").value = customer.email;
      document.getElementById("customer-phone").value = customer.phone;
      document.getElementById("customer-address").value = customer.address;
      document.getElementById("customer-name").focus();
    })
    .catch((error) => {
      closeCustomerForm();
      toast(error.message, true);
    });
}

function closeCustomerForm() {
  document.getElementById("modal").classList.remove("open");
  state.editingId = null;
}

async function saveCustomer(event) {
  event.preventDefault();

  const payload = {
    name: document.getElementById("customer-name").value,
    email: document.getElementById("customer-email").value,
    phone: document.getElementById("customer-phone").value,
    address: document.getElementById("customer-address").value,
  };

  const error = document.getElementById("form-error");

  try {
    if (state.editingId) {
      await api(`/api/customers/${state.editingId}`, {
        method: "PUT",
        body: JSON.stringify(payload),
      });

      toast("Customer updated.");
    } else {
      await api("/api/customers", {
        method: "POST",
        body: JSON.stringify(payload),
      });

      toast("Customer added.");
    }

    closeCustomerForm();
    await loadCustomers();
  } catch (err) {
    error.hidden = false;
    error.textContent = err.message;
  }
}

async function deleteCustomer(id) {
  if (!window.confirm("Delete this customer from ShopConnect?")) return;

  try {
    await api(`/api/customers/${id}`, { method: "DELETE" });

    toast("Customer deleted.");

    document.getElementById("customer-detail").hidden = true;

    await loadCustomers();
  } catch (error) {
    toast(error.message, true);
  }
}

async function loadOrders() {
  const query = document.getElementById("order-search").value.trim();
  const status = document.getElementById("order-status-filter").value;

  const params = new URLSearchParams();

  if (query) params.set("q", query);
  if (status) params.set("status", status);

  const payload = await api(`/api/orders?${params.toString()}`);

  document.getElementById("order-rows").innerHTML = payload.orders.length
    ? payload.orders.map(orderRow).join("")
    : emptyRow(6, "No orders match that filter.");
}

function orderRow(order) {
  const known = state.statuses.includes(order.status)
    ? ""
    : `<option value="${esc(order.status)}" selected>${esc(prettyStatus(order.status))}</option>`;

  const options = state.statuses
    .map((status) => {
      const selected = status === order.status ? "selected" : "";

      return `<option value="${esc(status)}" ${selected}>${esc(prettyStatus(status))}</option>`;
    })
    .join("");

  return `<tr>
    <td>#${esc(order.number)}${order.source === "woocommerce" ? '<span class="chip">Woo</span>' : ""}</td>
    <td>${esc(order.customer_name)}</td>
    <td>${esc(formatDate(order.order_date))}</td>
    <td>${esc(order.summary || "—")}</td>
    <td>
      <select class="status-select" data-action="status" data-id="${order.id}" data-current="${esc(order.status)}" aria-label="Status for order ${esc(order.number)}">
        ${known}${options}
      </select>
    </td>
    <td class="num">${esc(money(order.total))}</td>
  </tr>`;
}

async function updateStatus(select) {
  const previous = select.dataset.current;

  select.disabled = true;

  try {
    const result = await api(`/api/orders/${select.dataset.id}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status: select.value }),
    });

    select.dataset.current = select.value;

    toast(result.message);

    const stats = await api("/api/stats");
    setPendingBadge(stats.pending);
  } catch (error) {
    select.value = previous;
    toast(error.message, true);
  } finally {
    select.disabled = false;
  }
}

async function loadFollowUps() {
  const payload = await api("/api/follow-ups");

  setPendingBadge(payload.orders.length);

  const intro = document.getElementById("followup-intro");

  intro.textContent =
    state.ai.mode === "openai"
      ? `These orders are still pending. Edit a draft, or send the order facts to ${state.ai.model} for a rewrite. Nothing is emailed automatically.`
      : "These orders are still pending. The built-in writer prepared a draft you can edit and copy. Nothing is emailed automatically.";

  document.getElementById("followup-list").innerHTML = payload.orders.length
    ? payload.orders.map(followUpCard).join("")
    : '<p class="empty">No pending orders. The follow-up list is clear.</p>';
}

function followUpCard(order) {
  const label =
    state.ai.mode === "openai"
      ? "Improve with AI"
      : "Refresh built-in draft";

  return `<article class="draft-card" data-order-id="${order.id}">
    <h2>#${esc(order.number)} · ${esc(order.customer_name)}</h2>
    <p class="muted">${esc(order.customer_email)} · ${esc(formatDate(order.order_date))} · ${esc(money(order.total))} · ${esc(order.summary || "Pending order")}</p>
    <textarea class="draft" aria-label="Follow-up for order ${esc(order.number)}">${esc(order.draft)}</textarea>
    <div class="card-actions">
      <button type="button" class="btn btn-primary" data-action="improve" data-id="${order.id}">${label}</button>
      <button type="button" class="btn btn-ghost" data-action="copy" data-id="${order.id}">Copy message</button>
    </div>
    <p class="notice" hidden></p>
  </article>`;
}

async function improveDraft(button) {
  const card = button.closest(".draft-card");

  button.disabled = true;

  try {
    const result = await api("/api/ai/follow-up", {
      method: "POST",
      body: JSON.stringify({ order_id: Number(button.dataset.id) }),
    });

    card.querySelector(".draft").value = result.message;

    const notice = card.querySelector(".notice");
    notice.hidden = !result.notice;
    notice.textContent = result.notice || "";

    toast(
      result.source === "openai"
        ? "Draft rewritten with the AI service."
        : "Draft refreshed with the built-in writer."
    );
  } catch (error) {
    toast(error.message, true);
  } finally {
    button.disabled = false;
  }
}

async function copyDraft(button) {
  const text = button.closest(".draft-card").querySelector(".draft").value;

  try {
    await navigator.clipboard.writeText(text);
    toast("Message copied.");
  } catch {
    toast("Select the message and copy it manually.", true);
  }
}

async function syncStore() {
  const button = document.getElementById("sync-button");

  button.disabled = true;
  button.textContent = "Syncing…";

  try {
    const result = await api("/api/sync", { method: "POST" });

    toast(result.message);

    await loadMeta();
    refreshActiveView();
  } catch (error) {
    toast(error.message, true);
  } finally {
    button.disabled = false;
    button.textContent = "Sync from WooCommerce";
  }
}

async function resetSampleData() {
  const warning =
    state.integration && state.integration.woocommerce_configured
      ? "Replace the local ShopConnect records with sample data? The WooCommerce store itself is left as it is."
      : "Reload the sample customers and orders? Current local records will be replaced.";

  if (!window.confirm(warning)) return;

  try {
    const result = await api("/api/demo/reset", { method: "POST" });

    toast(result.message);

    await loadMeta();

    document.getElementById("customer-detail").hidden = true;

    refreshActiveView();
  } catch (error) {
    toast(error.message, true);
  }
}

function refreshActiveView() {
  const active = views.find((view) =>
    document.getElementById(`view-${view}`).classList.contains("active")
  );

  showView(active || "dashboard");
}

function setPendingBadge(count) {
  const badge = document.getElementById("nav-pending");

  badge.hidden = count <= 0;
  badge.textContent = String(count);
}

function statusPill(status) {
  const raw = String(status || "unknown");
  const cls = raw.toLowerCase().replace(/[^a-z0-9-]+/g, "");

  return `<span class="pill ${cls}">${esc(prettyStatus(raw))}</span>`;
}

function countPhrase(count, singular) {
  const amount = Number(count) || 0;

  return `${amount} ${singular}${amount === 1 ? "" : "s"}`;
}

function prettyStatus(status) {
  return String(status || "").replaceAll("-", " ");
}

function formatDate(value) {
  const parts = String(value || "")
    .slice(0, 10)
    .split("-")
    .map(Number);

  if (parts.length !== 3 || parts.some((part) => Number.isNaN(part))) {
    return value || "";
  }

  return new Date(parts[0], parts[1] - 1, parts[2]).toLocaleDateString(
    undefined,
    {
      month: "short",
      day: "numeric",
      year: "numeric",
    }
  );
}

// Indian Rupee currency formatting
function money(value) {
  const amount = Number(value);

  if (Number.isNaN(amount)) {
    return String(value ?? "");
  }

  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(amount);
}

function emptyRow(columns, message) {
  return `<tr><td class="empty" colspan="${columns}">${esc(message)}</td></tr>`;
}

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
    cache: "no-store",
    ...options,
  });

  const text = await response.text();

  let data = {};

  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = {};
    }
  }

  if (!response.ok) {
    throw new Error(detailMessage(data));
  }

  return data;
}

function detailMessage(data) {
  const detail = data.detail;

  if (typeof detail === "string") {
    return detail;
  }

  if (Array.isArray(detail)) {
    return detail
      .map((item) => {
        const loc = item.loc || [];
        const field = loc[loc.length - 1] || "value";

        return `${field}: ${item.msg}`;
      })
      .join(" ");
  }

  return "The request could not be completed.";
}

function toast(message, isError = false) {
  const node = document.getElementById("toast");

  node.textContent = message;
  node.style.background = isError ? "#9d2c2c" : "#1a2421";
  node.classList.add("show");

  clearTimeout(state.toastTimer);

  state.toastTimer = setTimeout(() => {
    node.classList.remove("show");
  }, 3200);
}