(() => {
  const ORDER_STEPS = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];

  const state = {
    mode: "login",
    sessionId: `web-${Math.random().toString(36).slice(2, 10)}`,
    user: null,
    pendingPreview: null,
    orderStream: null,
    tracesVisible: true,
    historyMonth: null,
    historyPrevMonth: null,
    historyNextMonth: null,
    historyPollTimer: null,
  };

  const $ = (id) => document.getElementById(id);

  async function api(path, options = {}) {
    const resp = await fetch(path, {
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        ...(options.headers || {}),
      },
      ...options,
    });
    const text = await resp.text();
    let data = null;
    try {
      data = text ? JSON.parse(text) : null;
    } catch {
      data = { detail: text };
    }
    if (!resp.ok) {
      const msg =
        data?.detail?.message ||
        (typeof data?.detail === "string" ? data.detail : null) ||
        `Request failed (${resp.status})`;
      throw new Error(msg);
    }
    return data;
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  function parseAllergens(raw) {
    return String(raw || "")
      .split(",")
      .map((s) => s.trim().toLowerCase())
      .filter(Boolean);
  }

  // ---- Auth ----
  function setAuthMode(mode) {
    state.mode = mode;
    const isSignup = mode === "signup";
    $("signup-extra").classList.toggle("hidden", !isSignup);
    $("auth-submit").textContent = isSignup ? "Create Account" : "Login";
    $("tab-login").className = isSignup
      ? "py-1.5 rounded-lg text-stone-500"
      : "py-1.5 rounded-lg bg-white shadow-sm";
    $("tab-signup").className = isSignup
      ? "py-1.5 rounded-lg bg-white shadow-sm"
      : "py-1.5 rounded-lg text-stone-500";
    $("auth-error").classList.add("hidden");
  }

  async function checkSession() {
    try {
      state.user = await api("/api/users/profile");
      onAuthenticated();
    } catch {
      $("auth-modal").classList.remove("hidden");
      $("header-user").classList.add("hidden");
      $("header-user").classList.remove("flex");
    }
  }

  function onAuthenticated() {
    $("auth-modal").classList.add("hidden");
    $("header-user").classList.remove("hidden");
    $("header-user").classList.add("flex");
    $("user-badge").textContent = `${state.user.city} • ${state.user.diet}`;
    state.historyMonth = null;
    refreshCart();
    refreshOrders();
    loadHistory(null);
    startHistoryAutoRefresh();
  }

  async function handleAuthSubmit(e) {
    e.preventDefault();
    const errEl = $("auth-error");
    errEl.classList.add("hidden");
    const email = $("auth-email").value.trim();
    const password = $("auth-password").value;

    try {
      if (state.mode === "signup") {
        await api("/api/auth/signup", {
          method: "POST",
          body: JSON.stringify({
            email,
            password,
            full_name: $("auth-name").value.trim(),
            city: $("auth-city").value,
            diet: $("auth-diet").value,
            allergens: parseAllergens($("auth-allergens").value),
            budget: Number($("auth-budget").value) || 500,
          }),
        });
      } else {
        await api("/api/auth/login", {
          method: "POST",
          body: JSON.stringify({ email, password }),
        });
      }
      state.user = await api("/api/users/profile");
      onAuthenticated();
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    }
  }

  async function handleLogout() {
    await api("/api/auth/logout", { method: "POST" }).catch(() => {});
    stopHistoryAutoRefresh();
    if (state.orderStream) {
      state.orderStream.close();
      state.orderStream = null;
    }
    state.user = null;
    state.historyMonth = null;
    state.historyPrevMonth = null;
    state.historyNextMonth = null;
    $("history-month-label").textContent = "This Month";
    $("btn-history-older").disabled = true;
    $("btn-history-newer").disabled = true;
    $("order-history").innerHTML = '<p class="text-xs text-stone-500 px-1">No past orders yet.</p>';
    $("order-tracker").innerHTML = '<p class="text-xs text-stone-500">No active orders yet.</p>';
    $("auth-modal").classList.remove("hidden");
    $("header-user").classList.add("hidden");
    $("header-user").classList.remove("flex");
  }

  // ---- Profile ----
  function openProfileModal() {
    if (!state.user) return;
    $("prof-name").value = state.user.full_name || "";
    $("prof-city").value = state.user.city || "Bengaluru";
    $("prof-diet").value = state.user.diet || "veg";
    $("prof-address").value = state.user.address || "";
    $("prof-allergens").value = (state.user.allergens || []).join(", ");
    $("prof-budget").value = state.user.budget ?? 500;
    $("profile-msg").classList.add("hidden");
    $("profile-modal").classList.remove("hidden");
  }

  async function handleProfileSave(e) {
    e.preventDefault();
    const updated = await api("/api/users/profile", {
      method: "PATCH",
      body: JSON.stringify({
        full_name: $("prof-name").value.trim(),
        city: $("prof-city").value,
        diet: $("prof-diet").value,
        address: $("prof-address").value.trim(),
        allergens: parseAllergens($("prof-allergens").value),
        budget: Number($("prof-budget").value) || 0,
      }),
    });
    state.user = updated;
    $("user-badge").textContent = `${updated.city} • ${updated.diet}`;
    $("profile-msg").textContent = "Profile saved!";
    $("profile-msg").classList.remove("hidden");
  }

  // ---- Tool Traces (inline per agent turn) ----
  function addTraceCard(trace, container) {
    if (!container) return;
    const card = document.createElement("div");
    card.className = "trace-card";
    const status = trace.status || "success";
    const detail =
      trace.result_summary ||
      (trace.args && Object.keys(trace.args).length
        ? JSON.stringify(trace.args)
        : "");
    card.innerHTML = `
      <div class="min-w-0">
        <div class="font-mono font-semibold text-stone-800 text-[11px]">${escapeHtml(trace.tool)}</div>
        ${detail ? `<div class="text-[11px] text-stone-500 break-words">${escapeHtml(detail)}</div>` : ""}
      </div>
      <span class="trace-badge ${escapeHtml(status)}">${escapeHtml(status)}</span>
    `;
    container.appendChild(card);
    $("chat-messages").scrollTop = $("chat-messages").scrollHeight;
  }

  function createBotTurn() {
    const turnEl = document.createElement("div");
    turnEl.className = "assistant-turn";

    const tracesEl = document.createElement("div");
    tracesEl.className = "inline-traces";

    const botEl = document.createElement("div");
    botEl.className = "chat-bubble bot text-sm";
    botEl.innerHTML = '<span class="typing-dot"></span><span class="typing-dot"></span><span class="typing-dot"></span>';

    turnEl.appendChild(tracesEl);
    turnEl.appendChild(botEl);
    $("chat-messages").appendChild(turnEl);
    $("chat-messages").scrollTop = $("chat-messages").scrollHeight;
    return { turnEl, tracesEl, botEl };
  }

  // ---- Chat SSE ----
  function appendMessage(role, text = "") {
    const el = document.createElement("div");
    el.className = `chat-bubble ${role} text-sm`;
    el.textContent = text;
    $("chat-messages").appendChild(el);
    $("chat-messages").scrollTop = $("chat-messages").scrollHeight;
    return el;
  }

  async function handleChatSubmit(e) {
    e.preventDefault();
    const input = $("chat-input");
    const message = input.value.trim();
    if (!message) return;

    input.value = "";
    $("chat-send").disabled = true;
    appendMessage("user", message);

    const { tracesEl, botEl } = createBotTurn();
    let streamedText = "";

    try {
      const resp = await fetch("/api/chat", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message, session_id: state.sessionId }),
      });

      if (!resp.ok) {
        throw new Error(`Chat failed (${resp.status})`);
      }

      const reader = resp.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });

        const chunks = buffer.split("\n\n");
        buffer = chunks.pop() || "";

        for (const chunk of chunks) {
          let eventName = "message";
          let dataLine = "";
          for (const line of chunk.split("\n")) {
            if (line.startsWith("event:")) eventName = line.slice(6).trim();
            if (line.startsWith("data:")) dataLine += line.slice(5).trim();
          }
          if (!dataLine) continue;
          const payload = JSON.parse(dataLine);

          if (eventName === "token") {
            streamedText += payload.text || "";
            botEl.textContent = streamedText;
            $("chat-messages").scrollTop = $("chat-messages").scrollHeight;
          } else if (eventName === "tool_call" || eventName === "tool_result") {
            addTraceCard(payload, tracesEl);
          } else if (eventName === "cart_update") {
            renderCart(payload);
          } else if (eventName === "order_update") {
            refreshOrders();
            loadHistory(null);
          } else if (eventName === "error") {
            botEl.className = "chat-bubble error text-sm";
            botEl.textContent = payload.message || "An error occurred.";
          }
        }
      }

      if (!streamedText && botEl.querySelector(".typing-dot")) {
        botEl.textContent = "Done.";
      }
    } catch (err) {
      botEl.className = "chat-bubble error text-sm";
      botEl.textContent = err.message;
    } finally {
      $("chat-send").disabled = false;
      input.focus();
    }
  }

  // ---- Cart ----
  async function refreshCart() {
    try {
      const cart = await api("/api/cart");
      renderCart(cart);
    } catch {
      // ignore if signed out
    }
  }

  function renderCart(cart) {
    const body = $("cart-body");
    const footer = $("cart-footer");
    const clearBtn = $("btn-clear-cart");

    if (!cart || !cart.items || cart.items.length === 0) {
      body.innerHTML = '<p class="text-xs text-stone-500">Your cart is empty.</p>';
      footer.classList.add("hidden");
      clearBtn.classList.add("hidden");
      return;
    }

    clearBtn.classList.remove("hidden");
    footer.classList.remove("hidden");
    $("cart-subtotal").textContent = `₹${cart.subtotal}`;
    $("cart-fee").textContent = `₹${cart.delivery_fee}`;
    $("cart-total").textContent = `₹${cart.total_amount}`;
    $("hv-warning").classList.toggle("hidden", !cart.requires_high_value_confirm);

    body.innerHTML = `
      <div class="text-xs font-medium text-stone-700">${escapeHtml(cart.restaurant_name || cart.restaurant_id)}</div>
      <div class="space-y-2">
        ${cart.items
          .map(
            (item) => `
          <div class="flex items-center justify-between gap-2 text-xs bg-stone-50 rounded-xl p-2 border border-stone-100">
            <div class="min-w-0">
              <div class="font-medium truncate">${escapeHtml(item.dish_name)}</div>
              <div class="text-stone-500">₹${item.unit_price} each</div>
            </div>
            <div class="flex items-center gap-1.5 flex-shrink-0">
              <button data-act="dec" data-id="${escapeHtml(item.dish_id)}" data-qty="${item.quantity - 1}" class="w-6 h-6 rounded-md border border-stone-300 bg-white hover:bg-stone-100">-</button>
              <span class="w-4 text-center font-semibold">${item.quantity}</span>
              <button data-act="inc" data-id="${escapeHtml(item.dish_id)}" data-qty="${item.quantity + 1}" class="w-6 h-6 rounded-md border border-stone-300 bg-white hover:bg-stone-100">+</button>
            </div>
          </div>`
          )
          .join("")}
      </div>
    `;

    body.querySelectorAll("button[data-act]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const dishId = btn.dataset.id;
        const qty = Number(btn.dataset.qty);
        const updated = await api(`/api/cart/items/${encodeURIComponent(dishId)}`, {
          method: "PATCH",
          body: JSON.stringify({ quantity: qty }),
        });
        renderCart(updated);
      });
    });
  }

  // ---- Orders ----
  async function handlePreviewOrder() {
    try {
      const preview = await api("/api/orders/preview", { method: "POST" });
      state.pendingPreview = preview;
      $("confirm-summary").innerHTML = `
        <div class="flex justify-between font-semibold"><span>${escapeHtml(preview.restaurant_name)}</span><span>ETA ${preview.eta_minutes} min</span></div>
        <div class="text-stone-500">Deliver to: ${escapeHtml(preview.delivery_address)}</div>
        <hr class="border-stone-200 my-1" />
        ${preview.items
          .map(
            (i) =>
              `<div class="flex justify-between"><span>${i.quantity}× ${escapeHtml(i.dish_name)}</span><span>₹${i.line_total}</span></div>`
          )
          .join("")}
        <hr class="border-stone-200 my-1" />
        <div class="flex justify-between text-stone-600"><span>Delivery fee</span><span>₹${preview.delivery_fee}</span></div>
        <div class="flex justify-between font-bold text-sm pt-0.5"><span>Total</span><span>₹${preview.total_amount}</span></div>
      `;
      $("confirm-hv-check").checked = false;
      $("confirm-hv-wrap").classList.toggle("hidden", !preview.requires_high_value_confirm);
      $("confirm-error").classList.add("hidden");
      $("confirm-modal").classList.remove("hidden");
    } catch (err) {
      appendMessage("error", err.message);
    }
  }

  async function handlePlaceOrder() {
    if (!state.pendingPreview) return;
    const errEl = $("confirm-error");
    errEl.classList.add("hidden");
    try {
      const order = await api("/api/orders/place", {
        method: "POST",
        body: JSON.stringify({
          confirmation_id: state.pendingPreview.confirmation_id,
          confirm_high_value: $("confirm-hv-check").checked,
        }),
      });
      $("confirm-modal").classList.add("hidden");
      state.pendingPreview = null;
      refreshCart();
      refreshOrders();
      loadHistory(null);
      openOrderStream(order.id);
    } catch (err) {
      errEl.textContent = err.message;
      errEl.classList.remove("hidden");
    }
  }

  async function loadHistory(month = state.historyMonth) {
    try {
      const qs = month ? `?month=${encodeURIComponent(month)}` : "";
      const page = await api(`/api/orders/history${qs}`);
      state.historyMonth = page.month;
      state.historyPrevMonth = page.prev_month;
      state.historyNextMonth = page.next_month;
      $("history-month-label").textContent = page.month_label;
      $("btn-history-older").disabled = !page.has_older;
      $("btn-history-newer").disabled = !page.has_newer;
      renderHistory(page.orders, page.month_label);
    } catch {
      // ignore if signed out
    }
  }

  function startHistoryAutoRefresh() {
    stopHistoryAutoRefresh();
    state.historyPollTimer = setInterval(() => {
      if (!state.user || document.visibilityState !== "visible") return;
      refreshOrders();
      // Keep the currently viewed month synced with any new orders in DB
      loadHistory(state.historyMonth);
    }, 10000);
  }

  function stopHistoryAutoRefresh() {
    if (state.historyPollTimer) {
      clearInterval(state.historyPollTimer);
      state.historyPollTimer = null;
    }
  }

  async function refreshOrders() {
    try {
      const orders = await api("/api/orders");
      renderOrders(orders);
      const active = orders.find((o) => !["DELIVERED", "CANCELLED"].includes(o.status));
      if (active) openOrderStream(active.id);
    } catch {
      // ignore if signed out
    }
  }

  function openOrderStream(orderId) {
    if (state.orderStream) {
      state.orderStream.close();
      state.orderStream = null;
    }
    const es = new EventSource(`/api/orders/${encodeURIComponent(orderId)}/stream`);
    es.addEventListener("order_update", () => {
      refreshOrders();
      loadHistory(state.historyMonth);
    });
    es.onerror = () => {
      es.close();
    };
    state.orderStream = es;
  }

  function formatHistoryDate(date) {
    return date.toLocaleDateString("en-IN", {
      day: "2-digit",
      month: "short",
      year: "numeric",
    });
  }

  function formatHistoryTime(date) {
    return date.toLocaleTimeString("en-IN", {
      hour: "2-digit",
      minute: "2-digit",
      hour12: true,
    });
  }

  function renderHistory(orders, monthLabel = "this month") {
    const container = $("order-history");
    if (!container) return;
    if (!orders || orders.length === 0) {
      container.innerHTML = `<p class="text-xs text-stone-500 px-1">No orders in ${escapeHtml(monthLabel)}.</p>`;
      return;
    }

    const sorted = [...orders].sort(
      (a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
    );

    const groups = [];
    const byKey = new Map();
    for (const order of sorted) {
      const dt = new Date(order.created_at);
      const key = `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, "0")}-${String(dt.getDate()).padStart(2, "0")}`;
      if (!byKey.has(key)) {
        const group = { key, label: formatHistoryDate(dt), total: 0, orders: [] };
        byKey.set(key, group);
        groups.push(group);
      }
      const group = byKey.get(key);
      group.orders.push({ order, dt });
      if (order.status !== "CANCELLED") {
        group.total += Number(order.total_amount) || 0;
      }
    }

    container.innerHTML = groups
      .map(
        (group) => `
      <div class="space-y-1.5">
        <div class="sticky top-0 z-10 flex items-center justify-between px-2 py-1 rounded-lg bg-stone-100 border border-stone-200 text-[11px] font-semibold text-stone-700">
          <span>${escapeHtml(group.label)}</span>
          <span class="text-orange-700">Total: ₹${group.total}</span>
        </div>
        <div class="space-y-1.5">
          ${group.orders
            .map(({ order, dt }) => {
              const restaurant = order.restaurant_name || order.restaurant_id;
              const isCancelled = order.status === "CANCELLED";
              const statusClass =
                order.status === "CANCELLED"
                  ? "bg-red-100 text-red-700"
                  : order.status === "DELIVERED"
                  ? "bg-emerald-100 text-emerald-700"
                  : "bg-orange-100 text-orange-700";
              const totalQty = (order.items || []).reduce((sum, i) => sum + (Number(i.quantity) || 0), 0);
              const itemsHtml = (order.items || [])
                .map(
                  (item) => `
                <div class="flex items-center justify-between gap-2 text-xs">
                  <span class="font-medium text-stone-800 truncate">${escapeHtml(item.dish_name)}</span>
                  <span class="text-[11px] text-stone-500 flex-shrink-0">Qty: ${item.quantity}</span>
                </div>`
                )
                .join("");
              return `
              <div class="rounded-xl border border-stone-100 bg-stone-50 p-2.5 space-y-1 ${isCancelled ? "opacity-75" : ""}">
                <div class="space-y-0.5">${itemsHtml}</div>
                <div class="flex items-center justify-between gap-2 text-[11px] text-stone-500 pt-0.5">
                  <span class="truncate">${escapeHtml(restaurant)}</span>
                  <span class="flex-shrink-0">${escapeHtml(formatHistoryTime(dt))}</span>
                </div>
                <div class="flex items-center justify-between gap-2 text-[11px] pt-1 border-t border-stone-200/70">
                  <div class="flex items-center gap-1.5 min-w-0">
                    <span class="px-1.5 py-0.5 rounded-full text-[9px] font-semibold uppercase ${statusClass}">${escapeHtml(order.status)}</span>
                    <span class="text-stone-500">Qty: ${totalQty}</span>
                  </div>
                  <span class="font-semibold text-stone-900 flex-shrink-0">Bill: ₹${order.total_amount}</span>
                </div>
              </div>`;
            })
            .join("")}
        </div>
      </div>`
      )
      .join("");
  }

  function renderOrders(orders) {
    const container = $("order-tracker");
    if (!orders || orders.length === 0) {
      container.innerHTML = '<p class="text-xs text-stone-500">No active orders yet.</p>';
      return;
    }

    const latest = orders[0];
    const currentIndex = ORDER_STEPS.indexOf(latest.status);
    const canCancel = ["PLACED", "ACCEPTED", "PREPARING"].includes(latest.status);
    const restaurant = latest.restaurant_name || latest.restaurant_id;
    const totalQty = (latest.items || []).reduce((sum, i) => sum + (Number(i.quantity) || 0), 0);
    const itemsHtml = (latest.items || [])
      .map(
        (item) => `
          <div class="flex items-center justify-between gap-2 text-xs">
            <span class="font-medium text-stone-800 truncate">${escapeHtml(item.dish_name)}</span>
            <span class="text-[11px] text-stone-500 flex-shrink-0">Qty: ${item.quantity}</span>
          </div>`
      )
      .join("");

    container.innerHTML = `
      <div class="space-y-2">
        <div class="flex items-center justify-between text-xs">
          <span class="font-mono font-semibold">${escapeHtml(latest.id)}</span>
          <span class="px-2 py-0.5 rounded-full text-[10px] font-semibold ${
            latest.status === "CANCELLED"
              ? "bg-red-100 text-red-700"
              : latest.status === "DELIVERED"
              ? "bg-emerald-100 text-emerald-700"
              : "bg-orange-100 text-orange-700"
          }">${escapeHtml(latest.status)}</span>
        </div>
        <div class="rounded-xl border border-stone-100 bg-stone-50 p-2.5 space-y-1">
          <div class="text-[11px] font-semibold text-stone-600 truncate">${escapeHtml(restaurant)}</div>
          <div class="space-y-0.5">${itemsHtml}</div>
          <div class="flex items-center justify-between text-[11px] text-stone-500 pt-1 border-t border-stone-200/70">
            <span>Total Qty: ${totalQty}</span>
            <span>ETA: ${latest.eta_minutes} min</span>
          </div>
        </div>
        <div class="text-xs text-stone-700 flex justify-between font-medium">
          <span>Total Bill</span>
          <span class="font-semibold text-stone-900">₹${latest.total_amount}</span>
        </div>
        ${
          latest.status !== "CANCELLED"
            ? `<div class="status-stepper">
                ${ORDER_STEPS.map((step, i) => {
                  const cls = i < currentIndex ? "done" : i === currentIndex ? "active" : "";
                  const label = step.replaceAll("_", " ").split(" ")[0];
                  return `<div class="status-step ${cls}"><div class="dot"></div>${escapeHtml(label)}</div>`;
                }).join("")}
              </div>`
            : ""
        }
        ${
          canCancel
            ? `<button id="btn-cancel-latest" data-id="${escapeHtml(latest.id)}" class="w-full mt-1 py-1.5 rounded-lg border border-red-200 text-red-600 hover:bg-red-50 text-xs font-medium transition">Cancel Order</button>`
            : ""
        }
      </div>
    `;

    const cancelBtn = $("btn-cancel-latest");
    if (cancelBtn) {
      cancelBtn.addEventListener("click", async () => {
        await api(`/api/orders/${encodeURIComponent(cancelBtn.dataset.id)}/cancel`, {
          method: "POST",
        });
        refreshOrders();
      });
    }
  }

  // ---- Wire Events ----
  $("tab-login").addEventListener("click", () => setAuthMode("login"));
  $("tab-signup").addEventListener("click", () => setAuthMode("signup"));
  $("auth-form").addEventListener("submit", handleAuthSubmit);
  $("btn-logout").addEventListener("click", handleLogout);

  $("btn-open-profile").addEventListener("click", openProfileModal);
  $("btn-close-profile").addEventListener("click", () => $("profile-modal").classList.add("hidden"));
  $("btn-cancel-profile").addEventListener("click", () => $("profile-modal").classList.add("hidden"));
  $("profile-form").addEventListener("submit", handleProfileSave);

  $("chat-form").addEventListener("submit", handleChatSubmit);
  $("btn-toggle-traces").addEventListener("click", () => {
    state.tracesVisible = !state.tracesVisible;
    $("chat-messages").classList.toggle("traces-hidden", !state.tracesVisible);
    $("btn-toggle-traces").textContent = state.tracesVisible ? "Hide Tool Traces" : "Show Tool Traces";
  });

  $("btn-clear-cart").addEventListener("click", async () => {
    renderCart(await api("/api/cart", { method: "DELETE" }));
  });
  $("btn-preview-order").addEventListener("click", handlePreviewOrder);
  $("btn-confirm-cancel").addEventListener("click", () => $("confirm-modal").classList.add("hidden"));
  $("btn-confirm-place").addEventListener("click", handlePlaceOrder);
  $("btn-refresh-orders").addEventListener("click", refreshOrders);
  $("btn-refresh-history").addEventListener("click", () => loadHistory(state.historyMonth));
  $("btn-history-older").addEventListener("click", () => {
    if (state.historyPrevMonth) loadHistory(state.historyPrevMonth);
  });
  $("btn-history-newer").addEventListener("click", () => {
    if (state.historyNextMonth) loadHistory(state.historyNextMonth);
  });

  checkSession();
})();
