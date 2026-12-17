/* ============================================================
   校园食堂菜品营养与订单管理系统 · 原生 JavaScript 单页应用
   数据全部来自 /api/*，页面不保存任何写死的业务数据。
   ============================================================ */

(() => {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

  const PAGE_META = {
    dashboard: ["数据总览", "今天也要让每一餐吃得明白、吃得安心。"],
    dishes: ["菜品管理", "维护在售菜品的价格、库存与每份营养数据。"],
    combos: ["套餐搭配", "把受欢迎的菜品组合成更省心、更划算的一餐。"],
    order: ["点餐下单", "选好这一餐，剩下的库存一致性交给数据库。"],
    orders: ["订单记录", "每一笔订单都有迹可循，每一次扣库存都在同一个事务里。"],
    sales: ["销量排行", "从成交数据里，看见同学们真正喜欢的味道。"],
    nutrition: ["营养统计", "用数据读懂每一道菜，让校园食堂吃得更健康。"],
  };

  const CATEGORY_EMOJI = { 1: "🍚", 2: "🍗", 3: "🥦", 4: "🥣", 5: "🥟", 6: "🥛" };
  const CATEGORY_COLOR = {
    1: ["badge-gold", "主食"],
    2: ["badge-orange", "荤菜"],
    3: ["badge-green", "素菜"],
    4: ["badge-blue", "汤品"],
    5: ["badge-purple", "小吃"],
    6: ["badge-teal", "饮品"],
  };

  const state = {
    view: "dashboard",
    categories: [],
    dishes: [],
    combos: [],
    orders: [],
    summary: null,
    sales: { dish: [], combo: [] },
    nutrition: { dishes: null, combos: null, categories: null },
    salesKind: "dish",
    nutritionKind: "dishes",
    dishFilter: { category_id: null, keyword: "" },
    orderCategory: "all",
    cart: new Map(),
    cartCustomer: "",
    comboDraft: [],
    confirmAction: null,
    navToken: 0,
  };

  // ---------------------------------------------------------------- helpers
  function esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, (ch) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[ch]));
  }

  const money = (value) => `¥${Number(value || 0).toFixed(2)}`;
  const fmt = (value, digits = 1) => Number(value || 0).toFixed(digits);
  const round1 = (value) => Math.round(Number(value || 0) * 10) / 10;

  function categoryEmoji(categoryId) {
    return CATEGORY_EMOJI[categoryId] || "🍽️";
  }

  function categoryBadge(categoryId, name) {
    const [klass] = CATEGORY_COLOR[categoryId] || ["badge-gray"];
    return `<span class="badge ${klass}">${esc(name)}</span>`;
  }

  function formatDateTime(value) {
    if (!value) return "—";
    return String(value).replace("T", " ").slice(0, 16);
  }

  function safeWidth(ratio) {
    return Math.max(0, Math.min(100, ratio * 100));
  }

  function loadingHTML(text = "正在加载数据…") {
    return `<div class="loading-state"><span class="spinner"></span><span>${esc(text)}</span></div>`;
  }

  function errorHTML(message) {
    return `<div class="error-state"><div class="empty-icon">🌿</div><strong>页面暂时没有加载出来</strong>
      <small>${esc(message || "请稍后重试")}</small>
      <button class="btn btn-secondary btn-sm" type="button" data-action="retry-view">重新加载</button></div>`;
  }

  async function api(path, options = {}) {
    const init = { method: options.method || "GET", headers: { ...(options.headers || {}) } };
    if (options.body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = typeof options.body === "string" ? options.body : JSON.stringify(options.body);
    }
    let response;
    try {
      response = await fetch(path, init);
    } catch (cause) {
      const error = new Error("无法连接后端服务，请确认服务已启动。");
      error.cause = cause;
      throw error;
    }
    let payload;
    try {
      payload = await response.json();
    } catch (cause) {
      const error = new Error(`服务返回了无法识别的内容（HTTP ${response.status}）`);
      error.cause = cause;
      throw error;
    }
    if (!response.ok || !payload.ok) {
      const error = new Error(payload?.error?.message || `请求失败（HTTP ${response.status}）`);
      error.code = payload?.error?.code || "HTTP_ERROR";
      error.status = response.status;
      error.details = payload?.error?.details;
      throw error;
    }
    return payload.data;
  }

  function showToast(message, type = "success") {
    const root = $("#toast-root");
    const icon = type === "success" ? "✓" : type === "error" ? "!" : "i";
    const node = document.createElement("div");
    node.className = `toast ${type}`;
    node.innerHTML = `<span>${icon}</span><span>${esc(message)}</span>`;
    root.appendChild(node);
    setTimeout(() => {
      node.classList.add("out");
      setTimeout(() => node.remove(), 240);
    }, 3200);
  }

  // ---------------------------------------------------------------- modal core
  function openModal(html) {
    const root = $("#modal-root");
    root.innerHTML = html;
    document.body.style.overflow = "hidden";
  }

  function closeModal() {
    $("#modal-root").innerHTML = "";
    document.body.style.overflow = "";
    state.confirmAction = null;
  }

  function showFormError(target, message) {
    if (!target) return;
    target.textContent = message;
    target.hidden = false;
  }

  function openConfirm({ icon = "❓", title, message, confirmText = "确认", danger = false, onConfirm }) {
    state.confirmAction = onConfirm;
    openModal(`<div class="modal-backdrop">
      <div class="modal-card compact" role="alertdialog" aria-modal="true" aria-label="${esc(title)}">
        <div class="confirm-card">
          <div class="confirm-icon ${danger ? "danger" : ""}">${icon}</div>
          <h3 class="confirm-title">${esc(title)}</h3>
          <p class="confirm-message">${esc(message)}</p>
          <p class="form-error confirm-error" id="confirm-error" hidden></p>
          <div class="confirm-actions">
            <button type="button" class="btn btn-secondary" data-action="confirm-cancel">取消</button>
            <button type="button" class="btn ${danger ? "btn-danger" : "btn-primary"}" data-action="confirm-accept">${esc(confirmText)}</button>
          </div>
        </div>
      </div>
    </div>`);
  }

  async function acceptConfirm(button) {
    if (!state.confirmAction) return;
    const callback = state.confirmAction;
    const label = button.textContent;
    button.disabled = true;
    button.textContent = "处理中…";
    try {
      await callback();
      closeModal();
    } catch (error) {
      button.disabled = false;
      button.textContent = label;
      showFormError($("#confirm-error"), error.message || "操作失败，请稍后重试");
    }
  }

  // ---------------------------------------------------------------- data loaders
  async function refreshCategories() {
    state.categories = await api("/api/categories");
  }
  async function refreshDishes() {
    state.dishes = await api("/api/dishes");
  }
  async function refreshCombos() {
    state.combos = await api("/api/combos");
  }
  async function refreshOrders() {
    state.orders = await api("/api/orders?limit=200");
  }

  async function checkHealth() {
    const pill = $("#db-pill");
    try {
      const info = await api("/api/health");
      pill.classList.remove("offline");
      pill.classList.add("online");
      $("#db-status").textContent = "MySQL 已连接";
      pill.title = `MySQL ${info.mysql_version} · ${info.database_name} · ${info.trigger_count} 个触发器 / ${info.view_count} 个视图`;
    } catch (error) {
      pill.classList.remove("online");
      pill.classList.add("offline");
      $("#db-status").textContent = "数据库未连接";
      pill.title = error.message || "数据库连接失败";
    }
  }

  async function loadView(view) {
    if (view === "dashboard") {
      const [summary, dishRank, comboRank] = await Promise.all([
        api("/api/stats/summary"),
        api("/api/stats/sales-ranking?type=dish&limit=6"),
        api("/api/stats/sales-ranking?type=combo&limit=6"),
      ]);
      state.summary = summary;
      state.sales.dish = dishRank;
      state.sales.combo = comboRank;
    } else if (view === "dishes") {
      await Promise.all([refreshCategories(), refreshDishes()]);
    } else if (view === "combos") {
      await Promise.all([refreshDishes(), refreshCombos()]);
    } else if (view === "order") {
      await Promise.all([refreshCategories(), refreshDishes(), refreshCombos()]);
      pruneCart();
    } else if (view === "orders") {
      await refreshOrders();
    } else if (view === "sales") {
      const [dishRank, comboRank] = await Promise.all([
        api("/api/stats/sales-ranking?type=dish&limit=10"),
        api("/api/stats/sales-ranking?type=combo&limit=10"),
      ]);
      state.sales.dish = dishRank;
      state.sales.combo = comboRank;
    } else if (view === "nutrition") {
      const kind = state.nutritionKind;
      state.nutrition[kind] = await api(`/api/stats/nutrition?type=${kind}`);
    }
  }

  // ---------------------------------------------------------------- routing
  function parseRoute() {
    const raw = location.hash.replace(/^#\/?/, "");
    const [view, query = ""] = raw.split("?");
    const allowed = Object.keys(PAGE_META);
    return {
      view: allowed.includes(view) ? view : "dashboard",
      params: new URLSearchParams(query),
    };
  }

  function go(view) {
    const target = `#/${view}`;
    if (location.hash === target) handleRoute();
    else location.hash = target;
  }

  async function handleRoute() {
    const { view, params } = parseRoute();
    state.view = view;
    if (view === "sales") {
      const kind = params.get("kind");
      state.salesKind = kind === "combo" ? "combo" : "dish";
    }
    if (view === "nutrition") {
      const kind = params.get("kind");
      state.nutritionKind = ["dishes", "combos", "categories"].includes(kind) ? kind : "dishes";
    }
    state.navToken += 1;
    const token = state.navToken;

    $$(".nav-item").forEach((item) => item.classList.toggle("active", item.dataset.nav === view));
    $$(".view").forEach((section) => section.classList.toggle("active", section.id === `view-${view}`));
    const [title, subtitle] = PAGE_META[view];
    $("#page-title").textContent = title;
    $("#page-subtitle").textContent = subtitle;
    document.title = `${title} · 校园食堂菜品营养与订单管理系统`;
    const container = $(`#view-${view}`);
    container.innerHTML = loadingHTML();
    window.scrollTo(0, 0);
    try {
      await loadView(view);
      if (token !== state.navToken) return;
      renderView(view);
    } catch (error) {
      if (token !== state.navToken) return;
      console.error(error);
      container.innerHTML = errorHTML(error.message);
      if (error.code === "DATABASE_UNAVAILABLE") checkHealth();
    }
  }

  function renderView(view) {
    const renderers = {
      dashboard: renderDashboard,
      dishes: renderDishes,
      combos: renderCombos,
      order: renderOrder,
      orders: renderOrders,
      sales: renderSales,
      nutrition: renderNutrition,
    };
    renderers[view]();
  }

  // ================================================================ dashboard
  function renderDashboard() {
    const s = state.summary;
    if (!s) return;
    const rankRows = state.sales.dish.slice(0, 5);
    const maxQty = Math.max(1, ...rankRows.map((row) => Number(row.total_qty)));
    const rankingHTML = rankRows.length ? rankRows.map((row, index) => {
      const qty = Number(row.total_qty);
      return `<div class="rank-item">
        <span class="rank-index">${index + 1}</span>
        <div class="rank-main">
          <div class="rank-line"><span class="rank-name">${esc(row.dish_name)}<small>${esc(row.category_name)}</small></span></div>
          <div class="bar-track"><div class="bar-fill" style="width:${safeWidth(qty / maxQty)}%"></div></div>
        </div>
        <span class="rank-qty">${qty}<small>份</small></span>
      </div>`;
    }).join("") : `<div class="empty-state" style="min-height:220px"><span class="empty-icon">🏆</span><strong>还没有销量数据</strong><small>完成第一笔订单后，这里会出现排行。</small></div>`;

    const alerts = s.low_stock || [];
    const alertsHTML = alerts.length ? alerts.map((item) => `<div class="alert-item">
        <div class="alert-icon">${item.stock_quantity === 0 ? "🚫" : "⚠️"}</div>
        <div class="alert-info"><div class="alert-name">${esc(item.dish_name)}</div>
          <div class="alert-meta">${esc(item.category_name)} · 预警线 10${esc(item.unit)}</div></div>
        <div class="alert-qty">${item.stock_quantity}<small>${esc(item.unit)}</small></div>
      </div>`).join("") : `<div class="all-good"><span>✅</span><span>所有在售菜品库存都很充足。</span></div>`;

    const topCombo = s.top_combo;
    const spotlight = topCombo ? `<div class="spotlight-card">
        <div class="spotlight-icon">🍱</div>
        <div class="spotlight-info"><div class="spotlight-kicker">人气套餐 NO.1</div>
          <div class="spotlight-name">${esc(topCombo.combo_name)}</div>
          <div class="spotlight-meta">累计销售额 ${money(topCombo.sales_amount)} · 点击「套餐搭配」查看全部</div></div>
        <div class="spotlight-qty">${Number(topCombo.total_qty)}<small>份已售</small></div>
      </div>` : "";

    $("#view-dashboard").innerHTML = `
      <div class="summary-grid">
        <div class="stat-card green"><div class="stat-icon">🥗</div>
          <div class="stat-info"><div class="stat-label">在售菜品</div>
            <div class="stat-value">${s.active_dishes}<small>道</small></div>
            <div class="stat-foot">平均热量 <b>${fmt(s.avg_dish_calories)} kcal</b> / 份</div></div></div>
        <div class="stat-card orange"><div class="stat-icon">🍱</div>
          <div class="stat-info"><div class="stat-label">在售套餐</div>
            <div class="stat-value">${s.active_combos}<small>款</small></div>
            <div class="stat-foot">菜品搭配 · 营养自动汇总</div></div></div>
        <div class="stat-card blue"><div class="stat-icon">🧾</div>
          <div class="stat-info"><div class="stat-label">累计订单</div>
            <div class="stat-value">${s.total_orders}<small>单</small></div>
            <div class="stat-foot">今日新增 <b>${s.today_orders} 单</b></div></div></div>
        <div class="stat-card gold"><div class="stat-icon">💰</div>
          <div class="stat-info"><div class="stat-label">累计营业额</div>
            <div class="stat-value">${money(s.total_revenue)}</div>
            <div class="stat-foot">今日营收 <b>${money(s.today_revenue)}</b></div></div></div>
      </div>
      <div class="dashboard-grid">
        <div class="panel">
          <div class="panel-head">
            <div><h2 class="panel-title">🔥 菜品热销榜 <small>销量含套餐带动的组成菜品</small></h2>
              <p class="panel-sub">按售出份数排序，榜单由数据库视图 v_dish_sales_ranking 实时计算。</p></div>
            <button type="button" class="panel-link" data-view="sales">查看完整排行 →</button>
          </div>
          <div class="rank-list">${rankingHTML}</div>
          <div class="dashboard-tip">💡 套餐卖得好，组成菜品的销量也会同步上升，这正是视图联动的意义。</div>
        </div>
        <div class="side-stack">
          <div class="panel alert-panel">
            <div class="panel-head" style="margin-bottom:12px">
              <div><h2 class="panel-title">📦 库存预警</h2><p class="panel-sub">库存 ≤ 10 的在售菜品</p></div>
              <span class="alert-count">${s.low_stock_count} 项待补</span>
            </div>
            <div class="alerts-list">${alertsHTML}</div>
            <div class="dashboard-tip" style="margin-top:11px">进入「菜品管理」编辑库存即可快速补货。</div>
          </div>
          ${spotlight}
        </div>
      </div>`;
  }

  // ================================================================ dishes
  function filteredDishes() {
    const keyword = state.dishFilter.keyword.trim().toLowerCase();
    return state.dishes.filter((dish) => {
      const matchCategory = !state.dishFilter.category_id || dish.category_id === state.dishFilter.category_id;
      const matchKeyword = !keyword || dish.dish_name.toLowerCase().includes(keyword) || String(dish.description || "").toLowerCase().includes(keyword);
      return matchCategory && matchKeyword;
    });
  }

  function dishRowsHTML() {
    const rows = filteredDishes();
    if (!rows.length) {
      return `<tr><td colspan="7"><div class="empty-state" style="min-height:250px;border:0;background:transparent">
        <span class="empty-icon">🔎</span><strong>没有找到符合条件的菜品</strong><small>试试更换分类或搜索关键词。</small></div></td></tr>`;
    }
    return rows.map((dish) => {
      const stock = Number(dish.stock_quantity);
      const low = stock <= 10;
      const status = stock === 0 ? `<span class="badge badge-red">已售罄</span>`
        : low ? `<span class="badge badge-orange">库存偏低</span>`
        : `<span class="badge badge-green"><span class="stock-ok-dot"></span>在售</span>`;
      return `<tr class="${low ? "low-stock-row" : ""}">
        <td><div class="dish-cell"><div class="dish-avatar cat-${dish.category_id}">${categoryEmoji(dish.category_id)}</div>
          <div><div class="dish-name">${esc(dish.dish_name)}</div>
          <div class="dish-desc" title="${esc(dish.description)}">${esc(dish.description || "暂无描述")}</div></div></div></td>
        <td>${categoryBadge(dish.category_id, dish.category_name)}</td>
        <td><span class="price-text num">${money(dish.price)}</span><span class="muted"> / ${esc(dish.unit)}</span></td>
        <td><div class="stock-cell"><span class="stock-number num">${stock}</span><span class="stock-unit">${esc(dish.unit)}</span></div></td>
        <td><div class="macro-inline"><span class="macro-main">${fmt(dish.calories_kcal)} <small>kcal</small></span>
          <span class="macro-sub">蛋白 ${fmt(dish.protein_g)}g · 脂肪 ${fmt(dish.fat_g)}g · 碳水 ${fmt(dish.carbohydrate_g)}g</span></div></td>
        <td>${status}</td>
        <td><div class="action-group">
          <button type="button" class="btn btn-ghost" data-action="dish-edit" data-id="${dish.dish_id}">编辑</button>
          <button type="button" class="btn btn-danger-ghost" data-action="dish-delete" data-id="${dish.dish_id}">下架</button>
        </div></td></tr>`;
    }).join("");
  }

  function dishCountHTML() {
    const rows = filteredDishes();
    const low = rows.filter((d) => Number(d.stock_quantity) <= 10).length;
    return `显示 <b>${rows.length}</b> / ${state.dishes.length} 道在售菜品${low ? ` · <span style="color:#c06a2a">${low} 道库存预警</span>` : ""}`;
  }

  function renderDishes() {
    const chips = [`<button type="button" class="chip ${state.dishFilter.category_id === null ? "active" : ""}" data-action="dish-filter" data-category="">全部</button>`];
    for (const category of state.categories) {
      const count = state.dishes.filter((d) => d.category_id === category.category_id).length;
      chips.push(`<button type="button" class="chip ${state.dishFilter.category_id === category.category_id ? "active" : ""}" data-action="dish-filter" data-category="${category.category_id}">${esc(category.category_name)} ${count}</button>`);
    }
    $("#view-dishes").innerHTML = `
      <div class="view-toolbar">
        <div class="toolbar-left">
          <div class="search-box"><span>🔍</span><input id="dish-search" type="search" autocomplete="off" placeholder="搜索菜品名称或描述…" value="${esc(state.dishFilter.keyword)}"></div>
          <div class="chip-row">${chips.join("")}</div>
        </div>
        <div class="toolbar-right"><span class="count-note" id="dish-count">${dishCountHTML()}</span>
          <button type="button" class="btn btn-primary" data-action="dish-add">＋ 新增菜品</button></div>
      </div>
      <div class="table-card"><div class="table-scroll">
        <table class="data-table dish-table" aria-label="在售菜品列表">
          <thead><tr><th>菜品</th><th>分类</th><th>单价</th><th>库存</th><th>每份营养</th><th>状态</th><th>操作</th></tr></thead>
          <tbody id="dish-rows">${dishRowsHTML()}</tbody>
        </table>
      </div></div>
      <p class="dashboard-tip">🌱 营养数据按每份可食部估算；修改价格、库存或营养值后立即生效，下架菜品不会影响历史订单。</p>`;
  }

  function refreshDishRowsOnly() {
    const tbody = $("#dish-rows");
    if (!tbody) return;
    tbody.innerHTML = dishRowsHTML();
    const count = $("#dish-count");
    if (count) count.innerHTML = dishCountHTML();
  }

  function numericValue(value, digits = 1) {
    return Number(value || 0).toFixed(digits);
  }

  function openDishModal(dish = null) {
    const editing = Boolean(dish);
    const categoryOptions = state.categories.map((category) =>
      `<option value="${category.category_id}" ${dish && dish.category_id === category.category_id ? "selected" : ""}>${esc(category.category_name)}</option>`).join("");
    openModal(`<div class="modal-backdrop">
      <div class="modal-card wide" role="dialog" aria-modal="true" aria-label="${editing ? "编辑菜品" : "新增菜品"}">
        <div class="modal-head"><div><h3 class="modal-title">${editing ? "✏️ 编辑菜品" : "🥗 新增菜品"}</h3>
          <p class="modal-sub">${editing ? `正在编辑「${esc(dish.dish_name)}」，保存后立即更新。` : "填写菜品基础信息与每份营养成分，带 * 为必填项。"}</p></div>
          <button type="button" class="modal-close" data-action="modal-close" aria-label="关闭">×</button></div>
        <form id="dish-form" data-id="${editing ? dish.dish_id : ""}" novalidate>
          <div class="modal-body">
            <div class="form-section-title">基础信息</div>
            <div class="form-grid">
              <div class="form-field"><label for="dish-name">菜品名称<em>*</em></label>
                <input id="dish-name" name="dish_name" maxlength="60" required placeholder="例如：香煎鸡腿排" value="${editing ? esc(dish.dish_name) : ""}"></div>
              <div class="form-field"><label for="dish-category">所属分类<em>*</em></label><select id="dish-category" name="category_id">${categoryOptions}</select></div>
              <div class="form-field"><label for="dish-unit">计量单位</label><input id="dish-unit" name="unit" maxlength="10" value="${editing ? esc(dish.unit) : "份"}"></div>
              <div class="form-field"><label for="dish-price">单价（元）<em>*</em></label><input id="dish-price" name="price" type="number" min="0.01" max="9999.99" step="0.01" value="${editing ? Number(dish.price).toFixed(2) : ""}" placeholder="0.00"></div>
              <div class="form-field"><label for="dish-stock">当前库存<em>*</em></label><input id="dish-stock" name="stock_quantity" type="number" min="0" step="1" value="${editing ? dish.stock_quantity : ""}" placeholder="0"></div>
              <div class="form-field"><label for="dish-active">上架状态</label><select id="dish-active" name="is_active"><option value="1" ${!editing || dish.is_active === 1 ? "selected" : ""}>在售</option><option value="0" ${editing && dish.is_active === 0 ? "selected" : ""}>下架</option></select></div>
              <div class="form-field span-3"><label for="dish-description">菜品描述</label><textarea id="dish-description" name="description" maxlength="255" placeholder="一句话介绍这道菜的口感、特色或主要食材">${editing ? esc(dish.description) : ""}</textarea></div>
            </div>
            <div class="form-section-title">每份营养成分（估算值）</div>
            <div class="form-grid">
              <div class="form-field"><label for="dish-kcal">热量（kcal）</label><input id="dish-kcal" name="calories_kcal" type="number" min="0" step="0.1" value="${editing ? numericValue(dish.calories_kcal) : ""}" placeholder="0.0"></div>
              <div class="form-field"><label for="dish-protein">蛋白质（g）</label><input id="dish-protein" name="protein_g" type="number" min="0" step="0.1" value="${editing ? numericValue(dish.protein_g) : ""}" placeholder="0.0"></div>
              <div class="form-field"><label for="dish-fat">脂肪（g）</label><input id="dish-fat" name="fat_g" type="number" min="0" step="0.1" value="${editing ? numericValue(dish.fat_g) : ""}" placeholder="0.0"></div>
              <div class="form-field"><label for="dish-carb">碳水化合物（g）</label><input id="dish-carb" name="carbohydrate_g" type="number" min="0" step="0.1" value="${editing ? numericValue(dish.carbohydrate_g) : ""}" placeholder="0.0"></div>
              <div class="form-field"><label for="dish-sodium">钠（mg）</label><input id="dish-sodium" name="sodium_mg" type="number" min="0" step="0.1" value="${editing ? numericValue(dish.sodium_mg) : ""}" placeholder="0.0"></div>
            </div>
          </div>
          <p class="form-error" id="dish-form-error" hidden></p>
          <div class="modal-foot"><button type="button" class="btn btn-secondary" data-action="modal-close">取消</button>
            <button type="submit" class="btn btn-primary">${editing ? "保存修改" : "新增菜品"}</button></div>
        </form>
      </div></div>`);
    setTimeout(() => $("#dish-name")?.focus(), 0);
  }

  async function submitDishForm(form) {
    const errorBox = $("#dish-form-error");
    errorBox.hidden = true;
    const el = form.elements;
    const num = (name) => Number(el[name].value);
    const payload = {
      dish_name: el.dish_name.value.trim(),
      category_id: Number(el.category_id.value),
      price: num("price"),
      stock_quantity: Math.trunc(num("stock_quantity")),
      unit: el.unit.value.trim() || "份",
      calories_kcal: el.calories_kcal.value === "" ? 0 : num("calories_kcal"),
      protein_g: el.protein_g.value === "" ? 0 : num("protein_g"),
      fat_g: el.fat_g.value === "" ? 0 : num("fat_g"),
      carbohydrate_g: el.carbohydrate_g.value === "" ? 0 : num("carbohydrate_g"),
      sodium_mg: el.sodium_mg.value === "" ? 0 : num("sodium_mg"),
      description: el.description.value.trim(),
      is_active: Number(el.is_active.value),
    };
    if (!payload.dish_name) return showFormError(errorBox, "请填写菜品名称");
    if (!Number.isFinite(payload.price) || payload.price <= 0) return showFormError(errorBox, "请输入大于 0 的单价");
    if (!Number.isInteger(payload.stock_quantity) || payload.stock_quantity < 0) return showFormError(errorBox, "库存必须是非负整数");
    for (const [key, value] of Object.entries(payload)) {
      if (["calories_kcal", "protein_g", "fat_g", "carbohydrate_g", "sodium_mg"].includes(key) && (!Number.isFinite(value) || value < 0)) {
        return showFormError(errorBox, "营养数据必须是非负数字");
      }
    }
    const formButton = form.querySelector('button[type="submit"]');
    const editingId = form.dataset.id;
    formButton.disabled = true;
    formButton.textContent = "保存中…";
    try {
      const saved = await api(editingId ? `/api/dishes/${editingId}` : "/api/dishes", { method: editingId ? "PUT" : "POST", body: payload });
      closeModal();
      showToast(editingId ? `已更新「${saved.dish_name}」` : `已新增菜品「${saved.dish_name}」`);
      await refreshDishes();
      renderDishes();
    } catch (error) {
      showFormError(errorBox, error.message);
      formButton.disabled = false;
      formButton.textContent = editingId ? "保存修改" : "新增菜品";
    }
  }

  // ================================================================ combos
  function renderCombos() {
    const cards = state.combos.map((combo) => {
      const ingredients = combo.items.map((item) =>
        `<span class="ingredient">${esc(item.dish_name)}<b>×${item.quantity}</b></span>`).join(`<span class="plus-sign">＋</span>`);
      return `<article class="combo-card">
        <div class="combo-card-top"><div class="combo-icon">🍱</div>
          <div class="combo-title-wrap"><h3 class="combo-name">${esc(combo.combo_name)}</h3>
            <p class="combo-desc" title="${esc(combo.description)}">${esc(combo.description || "食堂精选搭配")}</p></div>
          ${Number(combo.savings) > 0 ? `<span class="save-badge">省 ${money(combo.savings)}</span>` : ""}</div>
        <div class="ingredients">${ingredients}</div>
        <div class="combo-nutrient-row">
          <div class="mini-nutrient"><span>热量</span><strong>${fmt(combo.calories_kcal, 0)}<small>kcal</small></strong></div>
          <div class="mini-nutrient"><span>蛋白质</span><strong>${fmt(combo.protein_g)}<small>g</small></strong></div>
          <div class="mini-nutrient"><span>脂肪</span><strong>${fmt(combo.fat_g)}<small>g</small></strong></div>
          <div class="mini-nutrient"><span>碳水</span><strong>${fmt(combo.carbohydrate_g)}<small>g</small></strong></div>
        </div>
        <div class="combo-card-bottom">
          <div class="combo-price-area"><span class="combo-price">${money(combo.combo_price)}</span>
            ${Number(combo.savings) > 0 ? `<span class="orig-price">${money(combo.original_price)}</span>` : ""}</div>
          <div class="combo-actions"><button type="button" class="btn btn-ghost" data-action="combo-edit" data-id="${combo.combo_id}">编辑</button>
            <button type="button" class="btn btn-danger-ghost" data-action="combo-delete" data-id="${combo.combo_id}">下架</button></div>
        </div>
      </article>`;
    }).join("");
    $("#view-combos").innerHTML = `
      <div class="view-toolbar"><div class="count-note">共 <b>${state.combos.length}</b> 款在售套餐 · 营养合计由视图 <b>v_combo_nutrition</b> 按搭配数量实时汇总</div>
        <button type="button" class="btn btn-primary" data-action="combo-add">＋ 新建套餐</button></div>
      ${state.combos.length ? `<div class="combo-grid">${cards}</div>` : `<div class="empty-state"><span class="empty-icon">🍱</span><strong>还没有在售套餐</strong><small>点击右上角「新建套餐」，把菜品搭配成一顿好饭。</small></div>`}
      <p class="dashboard-tip">🧺 套餐至少搭配 2 种不同菜品；套餐价不能高于单品原价合计，售出时按各菜品数量自动扣减库存。</p>`;
  }

  function comboRowHTML(item, index) {
    const selectedDish = state.dishes.find((dish) => dish.dish_id === item.dish_id);
    const options = state.dishes.map((dish) =>
      `<option value="${dish.dish_id}" ${dish.dish_id === item.dish_id ? "selected" : ""}>${esc(dish.dish_name)}（${money(dish.price)}/${esc(dish.unit)}）</option>`).join("");
    const subtotal = selectedDish ? Number(selectedDish.price) * Number(item.quantity || 0) : 0;
    return `<div class="combo-item-row" data-index="${index}">
      <select class="ci-dish" aria-label="套餐组成菜品">${options}</select>
      <input class="ci-qty" type="number" min="1" max="99" step="1" value="${item.quantity}" aria-label="数量">
      <span class="ci-subtotal">${money(subtotal)}</span>
      <button type="button" class="ci-remove" data-action="combo-row-remove" data-index="${index}" title="移除该菜品" aria-label="移除该菜品">×</button>
    </div>`;
  }

  function updateComboBuilderTotals() {
    if (!$("#combo-form")) return;
    let original = 0;
    state.comboDraft.forEach((item, index) => {
      const dish = state.dishes.find((d) => d.dish_id === item.dish_id);
      const subtotal = dish ? Number(dish.price) * Number(item.quantity || 0) : 0;
      original += subtotal;
      const cell = $(`.combo-item-row[data-index="${index}"] .ci-subtotal`);
      if (cell) cell.textContent = money(subtotal);
    });
    const price = Number($("#combo-price")?.value || 0);
    $("#builder-original").textContent = money(original);
    $("#builder-price").textContent = money(price > 0 ? price : 0);
    const savingNode = $("#builder-saving");
    if (price > 0 && price <= original) {
      savingNode.textContent = `顾客可省 ${money(original - price)}`;
      savingNode.style.color = "#1b856d";
    } else if (price > original) {
      savingNode.textContent = "套餐价高于单品合计，请调整";
      savingNode.style.color = "#c75850";
    } else {
      savingNode.textContent = "填写套餐价后自动计算优惠";
      savingNode.style.color = "#74867f";
    }
  }

  function renderComboBuilder() {
    const container = $("#combo-item-rows");
    if (!container) return;
    if (!state.dishes.length) {
      container.innerHTML = `<p class="field-hint">暂无在售菜品，请先到「菜品管理」新增菜品。</p>`;
      return;
    }
    container.innerHTML = state.comboDraft.map(comboRowHTML).join("");
    updateComboBuilderTotals();
  }

  function openComboModal(combo = null) {
    if (state.dishes.length < 2) {
      showToast("至少需要 2 道在售菜品才能搭配套餐", "info");
      return;
    }
    const editing = Boolean(combo);
    state.comboDraft = editing
      ? combo.items.map((item) => ({ dish_id: item.dish_id, quantity: item.quantity }))
      : [{ dish_id: state.dishes[0].dish_id, quantity: 1 }, { dish_id: state.dishes[1].dish_id, quantity: 1 }];
    openModal(`<div class="modal-backdrop">
      <div class="modal-card wide" role="dialog" aria-modal="true" aria-label="${editing ? "编辑套餐" : "新建套餐"}">
        <div class="modal-head"><div><h3 class="modal-title">${editing ? "✏️ 编辑套餐" : "🍱 新建套餐"}</h3>
          <p class="modal-sub">${editing ? `正在编辑「${esc(combo.combo_name)}」，保存后搭配与营养合计同步更新。` : "给套餐起个名字、定个实惠价，再挑选至少两种菜品。"}</p></div>
          <button type="button" class="modal-close" data-action="modal-close" aria-label="关闭">×</button></div>
        <form id="combo-form" data-id="${editing ? combo.combo_id : ""}" novalidate>
          <div class="modal-body">
            <div class="form-section-title">套餐信息</div>
            <div class="form-grid" style="grid-template-columns:1.35fr .75fr 1.9fr;margin-bottom:14px">
              <div class="form-field"><label for="combo-name">套餐名称<em>*</em></label><input id="combo-name" name="combo_name" maxlength="80" placeholder="例如：元气鸡腿饭套餐" value="${editing ? esc(combo.combo_name) : ""}"></div>
              <div class="form-field"><label for="combo-price">套餐价（元）<em>*</em></label><input id="combo-price" name="combo_price" type="number" min="0.01" max="9999.99" step="0.01" placeholder="0.00" value="${editing ? Number(combo.combo_price).toFixed(2) : ""}"></div>
              <div class="form-field"><label for="combo-desc">套餐描述</label><input id="combo-desc" name="description" maxlength="255" placeholder="一句话介绍这套餐的亮点" value="${editing ? esc(combo.description) : ""}"></div>
            </div>
            <div class="form-section-title">套餐搭配（至少 2 种不同菜品）</div>
            <div class="combo-builder">
              <div class="combo-item-rows" id="combo-item-rows"></div>
              <div class="combo-builder-foot"><button type="button" class="link-btn" data-action="combo-row-add">＋ 添加一道菜品</button>
                <span class="field-hint">同一菜品只能选择一次，数量表示每份套餐包含的份数</span></div>
              <div class="combo-summary-bar" style="margin-top:10px">
                <span>单品原价合计 <b id="builder-original">¥0.00</b></span>
                <span>套餐价 <b id="builder-price">¥0.00</b></span>
                <span id="builder-saving">填写套餐价后自动计算优惠</span>
              </div>
            </div>
          </div>
          <p class="form-error" id="combo-form-error" hidden></p>
          <div class="modal-foot"><button type="button" class="btn btn-secondary" data-action="modal-close">取消</button>
            <button type="submit" class="btn btn-primary">${editing ? "保存修改" : "创建套餐"}</button></div>
        </form>
      </div></div>`);
    renderComboBuilder();
    setTimeout(() => $("#combo-name")?.focus(), 0);
  }

  function comboRowAdd() {
    const used = new Set(state.comboDraft.map((item) => item.dish_id));
    const next = state.dishes.find((dish) => !used.has(dish.dish_id));
    if (!next) {
      showToast("所有在售菜品都已经加入套餐了", "info");
      return;
    }
    state.comboDraft.push({ dish_id: next.dish_id, quantity: 1 });
    renderComboBuilder();
  }

  function comboRowRemove(index) {
    if (state.comboDraft.length <= 1) {
      showToast("套餐至少需要保留一种菜品", "info");
      return;
    }
    state.comboDraft.splice(index, 1);
    renderComboBuilder();
  }

  async function submitComboForm(form) {
    const errorBox = $("#combo-form-error");
    errorBox.hidden = true;
    const el = form.elements;
    const items = state.comboDraft.map((item) => ({ dish_id: Number(item.dish_id), quantity: Number(item.quantity) }));
    if (!el.combo_name.value.trim()) return showFormError(errorBox, "请填写套餐名称");
    if (items.length < 2) return showFormError(errorBox, "套餐至少需要搭配 2 种不同菜品");
    if (new Set(items.map((item) => item.dish_id)).size !== items.length) return showFormError(errorBox, "套餐中有重复的菜品，请调整搭配");
    if (items.some((item) => !Number.isInteger(item.quantity) || item.quantity < 1 || item.quantity > 99)) return showFormError(errorBox, "每种菜品的数量必须是 1 到 99 的整数");
    const price = Number(el.combo_price.value);
    if (!Number.isFinite(price) || price <= 0) return showFormError(errorBox, "请输入大于 0 的套餐价");
    const payload = { combo_name: el.combo_name.value.trim(), combo_price: price, description: el.description.value.trim(), items };
    const button = form.querySelector('button[type="submit"]');
    const editingId = form.dataset.id;
    button.disabled = true;
    button.textContent = "保存中…";
    try {
      const saved = await api(editingId ? `/api/combos/${editingId}` : "/api/combos", { method: editingId ? "PUT" : "POST", body: payload });
      closeModal();
      showToast(editingId ? `已更新套餐「${saved.combo_name}」` : `已创建套餐「${saved.combo_name}」`);
      await refreshCombos();
      renderCombos();
    } catch (error) {
      showFormError(errorBox, error.message);
      button.disabled = false;
      button.textContent = editingId ? "保存修改" : "创建套餐";
    }
  }

  // ================================================================ order
  function dishById(id) {
    return state.dishes.find((dish) => dish.dish_id === Number(id));
  }
  function comboById(id) {
    return state.combos.find((combo) => combo.combo_id === Number(id));
  }
  function comboAvailable(combo) {
    if (!combo.items.length) return 0;
    return Math.min(...combo.items.map((item) => Math.floor(Number(dishById(item.dish_id)?.stock_quantity || 0) / Number(item.quantity))));
  }
  function cartQty(type, id) {
    return state.cart.get(`${type}:${id}`) || 0;
  }

  function pruneCart() {
    for (const key of Array.from(state.cart.keys())) {
      const [type, rawId] = key.split(":");
      const id = Number(rawId);
      const info = type === "DISH" ? dishById(id) : comboById(id);
      const available = !info ? 0 : type === "DISH" ? Number(info.stock_quantity) : comboAvailable(info);
      if (!info || available <= 0) state.cart.delete(key);
      else state.cart.set(key, Math.min(state.cart.get(key), available));
    }
  }

  function cartLines() {
    const lines = [];
    for (const [key, qty] of state.cart.entries()) {
      if (!qty) continue;
      const [type, rawId] = key.split(":");
      const id = Number(rawId);
      const info = type === "DISH" ? dishById(id) : comboById(id);
      if (!info) continue;
      const price = Number(type === "DISH" ? info.price : info.combo_price);
      lines.push({ key, type, id, qty, info, price, name: type === "DISH" ? info.dish_name : info.combo_name });
    }
    return lines;
  }

  function cartTotal() {
    return cartLines().reduce((sum, line) => sum + line.price * line.qty, 0);
  }

  function cartHTML() {
    const lines = cartLines();
    const totalQty = lines.reduce((sum, line) => sum + line.qty, 0);
    const items = lines.length ? lines.map((line) => `<div class="cart-line">
      <div class="cart-line-info"><div class="cart-line-name">${line.type === "COMBO" ? "🍱 " : ""}${esc(line.name)}</div>
        <div class="cart-line-price">${money(line.price)} × ${line.qty}</div></div>
      <div class="qty-stepper"><button type="button" class="qty-btn" data-action="cart-dec" data-key="${line.key}" aria-label="减少">−</button>
        <span class="qty-value">${line.qty}</span><button type="button" class="qty-btn" data-action="cart-inc" data-key="${line.key}" aria-label="增加">＋</button></div>
      <button type="button" class="remove-btn" data-action="cart-remove" data-key="${line.key}" title="移除" aria-label="移除">✕</button>
    </div>`).join("") : `<div class="cart-empty"><span>🧺</span><div>还没有选择菜品</div><small>从左侧菜单挑选这一餐吧</small></div>`;
    return `<div class="cart-head"><h3 class="cart-title">🧾 当前订单</h3><span class="cart-badge">堂食 · 取餐</span></div>
      <label class="field-label" for="cart-customer">顾客称呼（选填）</label>
      <input class="text-input" id="cart-customer" maxlength="32" placeholder="例如：张同学" value="${esc(state.cartCustomer)}">
      <div class="cart-items">${items}</div>
      <div class="cart-summary">
        <div class="summary-row"><span>商品件数</span><span>${totalQty} 件</span></div>
        <div class="summary-row"><span>优惠</span><span>套餐价已直接计入</span></div>
        <div class="cart-total-row"><span>应付合计</span><strong id="cart-total">${money(cartTotal())}</strong></div>
        <button type="button" id="submit-order" class="btn btn-warm cart-submit" data-action="order-submit" ${lines.length ? "" : "disabled"}>提交订单 →</button>
        <div class="cart-note"><span>🛡️</span><span>提交后由 MySQL 事务写入订单，insert 触发器在同一事务中自动扣减库存。</span></div>
      </div>`;
  }

  function renderOrder() {
    const categoryId = state.orderCategory === "all" ? null : Number(state.orderCategory);
    const dishes = state.dishes.filter((dish) => categoryId === null || dish.category_id === categoryId);
    const comboHTML = state.combos.map((combo) => {
      const available = comboAvailable(combo);
      const remaining = available - cartQty("COMBO", combo.combo_id);
      const includes = combo.items.map((item) => `${item.dish_name}×${item.quantity}`).join(" + ");
      return `<article class="order-combo-card">
        <div class="oc-top"><div class="oc-icon">🍱</div><div style="min-width:0"><div class="oc-name">${esc(combo.combo_name)}</div>
          <div class="oc-desc" title="${esc(combo.description)}">${esc(combo.description || "")}</div></div></div>
        <div class="oc-includes" title="${esc(includes)}">${esc(includes)}</div>
        <div class="oc-bottom"><div><div class="oc-price">${money(combo.combo_price)}${Number(combo.savings) > 0 ? `<small>${money(combo.original_price)}</small>` : ""}</div>
          <div class="oc-nutri">${fmt(combo.calories_kcal, 0)} kcal · 蛋白 ${fmt(combo.protein_g)}g · 可售 ${available} 份</div></div>
          <button type="button" class="add-circle" data-action="cart-add-combo" data-id="${combo.combo_id}" ${remaining <= 0 ? "disabled" : ""} title="${remaining <= 0 ? "库存不足" : "加入订单"}">＋</button></div>
      </article>`;
    }).join("");
    const dishHTML = dishes.map((dish) => {
      const stock = Number(dish.stock_quantity);
      const remaining = stock - cartQty("DISH", dish.dish_id);
      const soldOut = stock <= 0;
      return `<article class="food-card ${soldOut ? "sold-out" : ""}">
        <div class="food-top"><div class="food-icon cat-${dish.category_id}">${categoryEmoji(dish.category_id)}</div>
          <span class="stock-tag ${stock === 0 ? "out" : stock <= 10 ? "low" : ""}">${soldOut ? "已售罄" : `库存 ${stock}${esc(dish.unit)}`}</span></div>
        <div class="food-name">${esc(dish.dish_name)}</div>
        <div class="food-desc">${esc(dish.description || "食堂精选菜品")}</div>
        <div class="food-bottom"><div class="food-price">${money(dish.price)}<small>${fmt(dish.calories_kcal, 0)} kcal</small></div>
          <button type="button" class="food-add" data-action="cart-add-dish" data-id="${dish.dish_id}" ${remaining <= 0 ? "disabled" : ""} title="${remaining <= 0 ? "库存不足" : "加入订单"}">＋</button></div>
      </article>`;
    }).join("");
    const chips = [`<button type="button" class="chip ${state.orderCategory === "all" ? "active" : ""}" data-action="order-cat" data-category="all">全部</button>`];
    for (const category of state.categories) {
      chips.push(`<button type="button" class="chip ${state.orderCategory === String(category.category_id) ? "active" : ""}" data-action="order-cat" data-category="${category.category_id}">${categoryEmoji(category.category_id)} ${esc(category.category_name)}</button>`);
    }
    $("#view-order").innerHTML = `<div class="order-layout">
      <div class="order-menu">
        <div class="menu-section-head"><h3>🍱 套餐推荐 <span class="badge badge-orange">搭配更划算</span></h3><span>售价已包含搭配优惠，库存按组成菜品实时计算</span></div>
        ${state.combos.length ? `<div class="order-combos">${comboHTML}</div>` : `<div class="empty-state" style="min-height:140px">暂无在售套餐</div>`}
        <div class="menu-section-head dish-section-head"><h3>🥗 单点菜品</h3><span>共 ${state.dishes.length} 道 · 每份营养与库存实时同步</span></div>
        <div class="chip-row" style="margin-bottom:12px">${chips.join("")}</div>
        <div class="order-dish-grid">${dishHTML || `<div class="empty-state" style="grid-column:1/-1">该分类暂无在售菜品</div>`}</div>
      </div>
      <aside class="cart-panel" aria-label="当前订单"><div id="cart-root">${cartHTML()}</div></aside>
    </div>`;
  }

  function updateCartUI() {
    const root = $("#cart-root");
    if (root) root.innerHTML = cartHTML();
    $$('[data-action="cart-add-dish"]').forEach((button) => {
      const dish = dishById(button.dataset.id);
      if (!dish) return;
      button.disabled = Number(dish.stock_quantity) - cartQty("DISH", dish.dish_id) <= 0;
    });
    $$('[data-action="cart-add-combo"]').forEach((button) => {
      const combo = comboById(button.dataset.id);
      if (!combo) return;
      button.disabled = comboAvailable(combo) - cartQty("COMBO", combo.combo_id) <= 0;
    });
  }

  function addToCart(type, id, amount = 1) {
    const numericId = Number(id);
    const key = `${type}:${numericId}`;
    const info = type === "DISH" ? dishById(numericId) : comboById(numericId);
    if (!info) return showToast("该商品已不在售，请刷新菜单", "error");
    const available = type === "DISH" ? Number(info.stock_quantity) : comboAvailable(info);
    const current = cartQty(type, numericId);
    if (current + amount > available) {
      return showToast(type === "DISH" ? `「${info.dish_name}」库存仅剩 ${available}${info.unit}` : `「${info.combo_name}」最多还能点 ${available} 份`, "error");
    }
    state.cart.set(key, current + amount);
    updateCartUI();
  }

  function changeCart(key, delta) {
    const current = state.cart.get(key) || 0;
    if (delta > 0) {
      const [type, rawId] = key.split(":");
      addToCart(type, Number(rawId), 1);
      return;
    }
    const next = current + delta;
    if (next <= 0) state.cart.delete(key);
    else state.cart.set(key, next);
    updateCartUI();
  }

  function openSuccessModal(order) {
    const itemText = order.items.map((item) => `${item.item_type === "COMBO" ? "🍱 " : ""}${item.item_name} ×${item.quantity}`).join("、");
    openModal(`<div class="modal-backdrop">
      <div class="modal-card compact" role="dialog" aria-modal="true" aria-label="下单成功">
        <div class="success-card">
          <div class="success-check">✓</div>
          <h3 class="success-title">下单成功！</h3>
          <p class="success-sub">订单已写入 MySQL，触发器已自动扣减库存。</p>
          <div class="success-receipt">
            <div class="receipt-row"><span>订单号</span><b>${esc(order.order_no)}</b></div>
            <div class="receipt-row"><span>顾客</span><b>${esc(order.customer_name)}</b></div>
            <div class="receipt-row"><span>商品</span><b>${esc(itemText)}</b></div>
            <div class="receipt-row total"><span>实付金额</span><strong>${money(order.total_amount)}</strong></div>
          </div>
          <div class="confirm-actions"><button type="button" class="btn btn-secondary" data-action="success-orders">查看订单记录</button>
            <button type="button" class="btn btn-primary" data-action="modal-close">继续点餐</button></div>
        </div>
      </div>
    </div>`);
  }

  async function submitOrder() {
    const lines = cartLines();
    if (!lines.length) return showToast("请先选择菜品或套餐", "info");
    const button = $("#submit-order");
    if (!button) return;
    button.disabled = true;
    button.textContent = "正在提交订单…";
    const payload = {
      customer_name: state.cartCustomer.trim(),
      items: lines.map((line) => ({ item_type: line.type, item_id: line.id, quantity: line.qty })),
    };
    try {
      const order = await api("/api/orders", { method: "POST", body: payload });
      state.cart.clear();
      state.cartCustomer = "";
      await Promise.all([refreshDishes(), refreshCombos()]);
      if (state.view === "order") renderOrder();
      openSuccessModal(order);
      showToast("下单成功，库存已自动扣减", "success");
      checkHealth();
    } catch (error) {
      showToast(error.message || "下单失败，请稍后重试", "error");
      if (["INSUFFICIENT_STOCK", "COMBO_UNAVAILABLE", "ITEM_UNAVAILABLE", "CONCURRENT_CONFLICT"].includes(error.code)) {
        await Promise.all([refreshDishes(), refreshCombos()]);
        pruneCart();
        if (state.view === "order") renderOrder();
      } else if ($("#submit-order")) {
        $("#submit-order").disabled = false;
        $("#submit-order").textContent = "提交订单 →";
      }
    }
  }

  // ================================================================ orders
  function renderOrders() {
    const orders = state.orders;
    if (!orders.length) {
      $("#view-orders").innerHTML = `<div class="empty-state"><span class="empty-icon">🧾</span><strong>还没有订单</strong><small>去「点餐下单」完成第一笔订单吧。</small></div>`;
      return;
    }
    const revenue = orders.reduce((sum, order) => sum + Number(order.total_amount), 0);
    const rows = orders.map((order) => {
      const chips = order.items.map((item) => `<span class="order-chip">${item.item_type === "COMBO" ? "🍱 " : ""}<b>×${item.quantity}</b> ${esc(item.item_name)}</span>`).join("");
      return `<tr>
        <td><div class="order-row-no"><span class="order-no">${esc(order.order_no)}</span><span class="customer-tag">👤 ${esc(order.customer_name)}</span></div></td>
        <td><div class="order-chip-list">${chips}</div></td>
        <td class="num">${order.total_quantity}</td>
        <td><span class="order-total num">${money(order.total_amount)}</span></td>
        <td><span class="order-time num">${esc(formatDateTime(order.created_at))}</span></td>
        <td><span class="status-pill">已完成</span></td></tr>`;
    }).join("");
    $("#view-orders").innerHTML = `<div class="info-strip"><span>🛡️</span><span>每笔订单均由 <b>MySQL 事务</b> 原子写入；订单明细插入后由触发器 <b>trg_order_item_deduct_stock</b> 自动扣减库存，金额为服务端按当前菜价计算。</span></div>
      <div class="orders-meta">共 <strong>${orders.length}</strong> 笔订单 · 累计营业额 <strong>${money(revenue)}</strong> · 按时间倒序</div>
      <div class="table-card"><div class="table-scroll">
        <table class="data-table" aria-label="订单记录">
          <thead><tr><th>订单信息</th><th>商品明细</th><th>件数</th><th>实付金额</th><th>下单时间</th><th>状态</th></tr></thead>
          <tbody>${rows}</tbody></table>
      </div><div class="orders-foot">仅展示最近 200 笔订单 · 订单明细中的名称为下单时快照</div></div>`;
  }

  // ================================================================ sales
  function renderSales() {
    const kind = state.salesKind;
    const isDish = kind === "dish";
    const rows = state.sales[kind] || [];
    const maxQty = Math.max(1, ...rows.map((row) => Number(row.total_qty)));
    const medal = ["🥇", "🥈", "🥉"];
    const podium = rows.slice(0, 3).map((row, index) => {
      const qty = Number(row.total_qty);
      const name = isDish ? row.dish_name : row.combo_name;
      const sub = isDish ? `单点 ${Number(row.direct_qty)} 份 · 套餐带动 ${Number(row.combo_qty)} 份` : `销售额 ${money(row.sales_amount)} · 每份 ${money(row.combo_price)}`;
      return `<div class="podium-card rank-${index + 1}"><div class="podium-medal">${medal[index]}</div>
        <div class="podium-info"><div class="podium-rank">TOP ${index + 1}</div><div class="podium-name">${esc(name)}</div><div class="podium-sub">${esc(sub)}</div></div>
        <div class="podium-number"><strong>${qty}</strong><small>份销量</small></div></div>`;
    }).join("");

    let tableHTML;
    if (!rows.length) {
      tableHTML = `<div class="empty-state" style="border:0"><span class="empty-icon">📊</span><strong>暂无销量数据</strong><small>完成订单后，这里会自动生成排行。</small></div>`;
    } else if (isDish) {
      tableHTML = `<table class="data-table ranking-table" aria-label="菜品销量排行榜">
        <thead><tr><th>排名</th><th>菜品名称</th><th>分类</th><th>销售构成</th><th>总销量（含套餐带动）</th><th>单点销售额</th></tr></thead>
        <tbody>${rows.map((row) => {
          const qty = Number(row.total_qty);
          return `<tr><td class="rank-cell"><span class="rank-medal r${row.sales_rank}">${row.sales_rank}</span></td>
            <td><span class="sales-item-name">${esc(row.dish_name)}</span></td>
            <td><span class="badge badge-gray">${esc(row.category_name)}</span></td>
            <td><span class="badge badge-green">单点 ${Number(row.direct_qty)} 份</span> <span class="badge badge-orange">套餐带动 ${Number(row.combo_qty)} 份</span></td>
            <td><div class="sales-bar-wrap"><div class="sales-bar"><i style="width:${safeWidth(qty / maxQty)}%"></i></div><b>${qty}</b></div></td>
            <td><span class="nutri-number">${money(row.direct_revenue)}</span></td></tr>`;
        }).join("")}</tbody></table>`;
    } else {
      tableHTML = `<table class="data-table ranking-table" aria-label="套餐销量排行榜">
        <thead><tr><th>排名</th><th>套餐名称</th><th>套餐价</th><th>累计销量</th><th>累计销售额</th></tr></thead>
        <tbody>${rows.map((row) => {
          const qty = Number(row.total_qty);
          return `<tr><td class="rank-cell"><span class="rank-medal r${row.sales_rank}">${row.sales_rank}</span></td>
            <td><span class="sales-item-name">🍱 ${esc(row.combo_name)}</span></td>
            <td><span class="nutri-number">${money(row.combo_price)}</span></td>
            <td><div class="sales-bar-wrap"><div class="sales-bar gold"><i style="width:${safeWidth(qty / maxQty)}%"></i></div><b>${qty}</b></div></td>
            <td><span class="nutri-number energy">${money(row.sales_amount)}</span></td></tr>`;
        }).join("")}</tbody></table>`;
    }
    $("#view-sales").innerHTML = `<div class="view-toolbar"><div class="segmented" role="tablist" aria-label="排行类型">
        <button type="button" class="segmented-btn ${isDish ? "active" : ""}" data-action="sales-kind" data-kind="dish" role="tab">🥗 菜品排行</button>
        <button type="button" class="segmented-btn ${!isDish ? "active" : ""}" data-action="sales-kind" data-kind="combo" role="tab">🍱 套餐排行</button></div>
      <span class="count-note">数据来源：<b>${isDish ? "v_dish_sales_ranking" : "v_combo_sales_ranking"}</b> · 实时视图</span></div>
      ${podium ? `<div class="podium-grid">${podium}</div>` : ""}
      <div class="table-card">${tableHTML}</div>
      <p class="sales-note"><span>💡</span><span>${isDish ? "菜品总销量 = 直接单点份数 + 作为套餐组成菜品售出的份数；例如一份「元气鸡腿饭套餐」会同时为鸡腿排、杂粮饭和西兰花各贡献 1 份销量。" : "套餐销量按订单明细中的套餐份数统计；销售额为下单时的成交单价 × 数量。销量并列时使用 DENSE_RANK 并列排名。"}</span></p>`;
  }

  // ================================================================ nutrition
  function renderNutrition() {
    const kind = state.nutritionKind;
    const rows = state.nutrition[kind] || [];
    const isDishes = kind === "dishes";
    const isCombos = kind === "combos";
    const isCategories = kind === "categories";
    const calorieKey = isCategories ? "avg_calories_kcal" : "calories_kcal";
    const proteinKey = isCategories ? "avg_protein_g" : "protein_g";
    const fatKey = isCategories ? "avg_fat_g" : "fat_g";
    const carbKey = isCategories ? "avg_carbohydrate_g" : "carbohydrate_g";
    const sodiumKey = isCategories ? "avg_sodium_mg" : "sodium_mg";
    const average = (key) => rows.length ? rows.reduce((sum, row) => sum + Number(row[key] || 0), 0) / rows.length : 0;
    const avgKcal = average(calorieKey);
    const avgProtein = average(proteinKey);
    const avgFat = average(fatKey);
    const avgCarb = average(carbKey);
    const avgSodium = average(sodiumKey);
    const maxKcal = Math.max(1, ...rows.map((row) => Number(row[calorieKey] || 0)));
    const tabs = [
      ["dishes", "🥗 菜品营养"],
      ["combos", "🍱 套餐营养"],
      ["categories", "📊 分类概览"],
    ];
    const scope = isDishes ? `每份 · ${rows.length} 道在售菜品` : isCombos ? `每套 · ${rows.length} 款在售套餐` : `各分类均值 · ${rows.length} 个分类`;

    const stats = `<div class="nutrition-stats-grid">
      <div class="nutri-stat"><div class="ns-icon" style="--ns-bg:#fff1e4">🔥</div><div class="ns-info"><div class="ns-label">平均热量</div><div class="ns-value">${fmt(avgKcal)}<small>kcal</small></div><div class="ns-note">${scope}</div></div></div>
      <div class="nutri-stat"><div class="ns-icon" style="--ns-bg:#e4f6ef">💪</div><div class="ns-info"><div class="ns-label">平均蛋白质</div><div class="ns-value">${fmt(avgProtein)}<small>g</small></div><div class="ns-note">${scope}</div></div></div>
      <div class="nutri-stat"><div class="ns-icon" style="--ns-bg:#fff6dd">🥑</div><div class="ns-info"><div class="ns-label">平均脂肪</div><div class="ns-value">${fmt(avgFat)}<small>g</small></div><div class="ns-note">${scope}</div></div></div>
      <div class="nutri-stat"><div class="ns-icon" style="--ns-bg:#f1edff">🍞</div><div class="ns-info"><div class="ns-label">平均碳水化合物</div><div class="ns-value">${fmt(avgCarb)}<small>g</small></div><div class="ns-note">${scope}</div></div></div>
      <div class="nutri-stat"><div class="ns-icon" style="--ns-bg:#ffeded">🧂</div><div class="ns-info"><div class="ns-label">平均钠</div><div class="ns-value">${fmt(avgSodium)}<small>mg</small></div><div class="ns-note">${scope}</div></div></div>
    </div>`;

    let tableHTML = "";
    if (!rows.length) {
      tableHTML = `<div class="empty-state" style="border:0"><span class="empty-icon">🥬</span><strong>暂无营养数据</strong><small>请确认已有在售菜品或套餐。</small></div>`;
    } else if (isDishes) {
      tableHTML = `<table class="data-table nutri-table" aria-label="菜品营养统计"><thead><tr>
          <th>菜品</th><th>分类</th><th><span class="head-dot dot-energy"></span>热量 kcal</th><th><span class="head-dot dot-protein"></span>蛋白质 g</th><th><span class="head-dot dot-fat"></span>脂肪 g</th><th><span class="head-dot dot-carb"></span>碳水 g</th><th><span class="head-dot dot-sodium"></span>钠 mg</th></tr></thead>
        <tbody>${rows.map((row) => `<tr>
          <td><div class="dish-cell" style="min-width:120px"><div class="dish-avatar cat-${row.category_id}" style="width:31px;height:31px;flex-basis:31px;font-size:16px;border-radius:9px">${categoryEmoji(row.category_id)}</div><div class="dish-name">${esc(row.dish_name)}<span class="muted" style="font-weight:400;font-size:10px"> / ${esc(row.unit)}</span></div></div></td>
          <td>${categoryBadge(row.category_id, row.category_name)}</td>
          <td><div class="nutri-energy-bar"><div class="bar-track"><div class="bar-fill" style="width:${safeWidth(Number(row.calories_kcal) / maxKcal)}%"></div></div><b>${fmt(row.calories_kcal)}</b></div></td>
          <td><span class="nutri-number protein">${fmt(row.protein_g)}</span></td><td><span class="nutri-number fat">${fmt(row.fat_g)}</span></td>
          <td><span class="nutri-number carb">${fmt(row.carbohydrate_g)}</span></td><td><span class="nutri-number">${fmt(row.sodium_mg)}</span></td></tr>`).join("")}</tbody></table>`;
    } else if (isCombos) {
      tableHTML = `<table class="data-table nutri-table" aria-label="套餐营养统计"><thead><tr>
          <th>套餐</th><th>套餐价</th><th><span class="head-dot dot-energy"></span>热量 kcal</th><th><span class="head-dot dot-protein"></span>蛋白质 g</th><th><span class="head-dot dot-fat"></span>脂肪 g</th><th><span class="head-dot dot-carb"></span>碳水 g</th><th><span class="head-dot dot-sodium"></span>钠 mg</th></tr></thead>
        <tbody>${rows.map((row) => `<tr>
          <td><div style="display:flex;align-items:center;gap:8px"><span style="font-size:18px">🍱</span><div><div class="dish-name">${esc(row.combo_name)}</div><div class="dish-desc" style="max-width:330px">${esc(row.description || "")}</div></div></div></td>
          <td><span class="nutri-number energy">${money(row.combo_price)}</span></td>
          <td><div class="nutri-energy-bar"><div class="bar-track"><div class="bar-fill" style="width:${safeWidth(Number(row.calories_kcal) / maxKcal)}%"></div></div><b>${fmt(row.calories_kcal)}</b></div></td>
          <td><span class="nutri-number protein">${fmt(row.protein_g)}</span></td><td><span class="nutri-number fat">${fmt(row.fat_g)}</span></td>
          <td><span class="nutri-number carb">${fmt(row.carbohydrate_g)}</span></td><td><span class="nutri-number">${fmt(row.sodium_mg)}</span></td></tr>`).join("")}</tbody></table>`;
    } else {
      tableHTML = `<table class="data-table nutri-table" aria-label="分类营养概览"><thead><tr>
          <th>分类</th><th>在售菜品数</th><th><span class="head-dot dot-energy"></span>平均热量 kcal</th><th><span class="head-dot dot-protein"></span>平均蛋白质 g</th><th><span class="head-dot dot-fat"></span>平均脂肪 g</th><th><span class="head-dot dot-carb"></span>平均碳水 g</th><th><span class="head-dot dot-sodium"></span>平均钠 mg</th></tr></thead>
        <tbody>${rows.map((row) => `<tr>
          <td><div style="display:flex;align-items:center;gap:9px"><span style="font-size:19px">${categoryEmoji(row.category_id)}</span>${categoryBadge(row.category_id, row.category_name)}</div></td>
          <td><span class="nutri-number">${row.dish_count} <span class="muted" style="font-weight:400;font-size:10.5px">道</span></span></td>
          <td><div class="nutri-energy-bar"><div class="bar-track"><div class="bar-fill" style="width:${safeWidth(Number(row.avg_calories_kcal) / maxKcal)}%"></div></div><b>${fmt(row.avg_calories_kcal)}</b></div></td>
          <td><span class="nutri-number protein">${fmt(row.avg_protein_g)}</span></td><td><span class="nutri-number fat">${fmt(row.avg_fat_g)}</span></td>
          <td><span class="nutri-number carb">${fmt(row.avg_carbohydrate_g)}</span></td><td><span class="nutri-number">${fmt(row.avg_sodium_mg)}</span></td></tr>`).join("")}</tbody></table>`;
    }

    const note = isDishes
      ? "菜品数据来自视图 <b>v_dish_nutrition</b>，展示每份可食部的热量与三大产能营养素、钠含量。"
      : isCombos
        ? "套餐数据来自视图 <b>v_combo_nutrition</b>：把套餐内每种菜品营养 × 搭配份数后加权求和，套餐替换或下架菜品后自动变化。"
        : "分类数据来自视图 <b>v_nutrition_by_category</b>：按在售菜品分类计算每份平均值，适合比较不同类别的大致营养特点。";

    $("#view-nutrition").innerHTML = `<div class="view-toolbar"><div class="segmented" role="tablist" aria-label="营养统计范围">
        ${tabs.map(([key, label]) => `<button type="button" class="segmented-btn ${kind === key ? "active" : ""}" data-action="nutrition-kind" data-kind="${key}" role="tab">${label}</button>`).join("")}
      </div><span class="count-note">全部由数据库视图实时统计</span></div>
      ${stats}<div class="table-card">${tableHTML}</div>
      <div class="nutrition-footnote">📌 ${note} 表中数值为每份/每套（分类为每道菜平均）估算值，保留 1 位小数，仅供校园食堂配餐参考，不构成医学营养建议。</div>`;
  }

  // ================================================================ events
  document.addEventListener("click", (event) => {
    const target = event.target;
    if (target.classList?.contains("modal-backdrop")) {
      closeModal();
      return;
    }
    const navButton = target.closest("[data-nav]");
    if (navButton) {
      go(navButton.dataset.nav);
      return;
    }
    const viewLink = target.closest("[data-view]");
    if (viewLink) {
      go(viewLink.dataset.view);
      return;
    }
    const actionEl = target.closest("[data-action]");
    if (!actionEl) return;
    const action = actionEl.dataset.action;
    try {
      switch (action) {
        case "retry-view":
          handleRoute();
          break;
        case "modal-close":
          closeModal();
          break;
        case "confirm-cancel":
          closeModal();
          break;
        case "confirm-accept":
          acceptConfirm(actionEl);
          break;
        case "dish-filter":
          state.dishFilter.category_id = actionEl.dataset.category ? Number(actionEl.dataset.category) : null;
          renderDishes();
          break;
        case "dish-add":
          openDishModal();
          break;
        case "dish-edit": {
          const dish = dishById(actionEl.dataset.id);
          if (dish) openDishModal(dish);
          break;
        }
        case "dish-delete": {
          const dish = dishById(actionEl.dataset.id);
          if (!dish) break;
          const id = dish.dish_id;
          openConfirm({
            icon: "📦", danger: true, title: "下架这道菜品？", confirmText: "确认下架",
            message: `「${dish.dish_name}」下架后不会出现在点餐菜单与新套餐中，历史订单和销量统计仍会保留。`,
            onConfirm: async () => {
              await api(`/api/dishes/${id}`, { method: "DELETE" });
              showToast(`已下架「${dish.dish_name}」`);
              await refreshDishes();
              if (state.view === "dishes") renderDishes();
            },
          });
          break;
        }
        case "combo-add":
          openComboModal();
          break;
        case "combo-edit": {
          const combo = comboById(actionEl.dataset.id);
          if (combo) openComboModal(combo);
          break;
        }
        case "combo-delete": {
          const combo = comboById(actionEl.dataset.id);
          if (!combo) break;
          const id = combo.combo_id;
          openConfirm({
            icon: "🍱", danger: true, title: "下架这款套餐？", confirmText: "确认下架",
            message: `「${combo.combo_name}」将不再出现在套餐列表和点餐菜单中，已经售出的历史订单不受影响。`,
            onConfirm: async () => {
              await api(`/api/combos/${id}`, { method: "DELETE" });
              showToast(`已下架套餐「${combo.combo_name}」`);
              await refreshCombos();
              if (state.view === "combos") renderCombos();
            },
          });
          break;
        }
        case "combo-row-add":
          comboRowAdd();
          break;
        case "combo-row-remove":
          comboRowRemove(Number(actionEl.dataset.index));
          break;
        case "order-cat": {
          const scrollY = window.scrollY;
          state.orderCategory = actionEl.dataset.category;
          renderOrder();
          window.scrollTo(0, scrollY);
          break;
        }
        case "cart-add-dish":
          addToCart("DISH", actionEl.dataset.id);
          break;
        case "cart-add-combo":
          addToCart("COMBO", actionEl.dataset.id);
          break;
        case "cart-inc":
          changeCart(actionEl.dataset.key, 1);
          break;
        case "cart-dec":
          changeCart(actionEl.dataset.key, -1);
          break;
        case "cart-remove":
          state.cart.delete(actionEl.dataset.key);
          updateCartUI();
          break;
        case "order-submit":
          submitOrder();
          break;
        case "success-orders":
          closeModal();
          go("orders");
          break;
        case "sales-kind":
          if (actionEl.dataset.kind !== state.salesKind) location.hash = `#/sales?kind=${actionEl.dataset.kind}`;
          break;
        case "nutrition-kind":
          if (actionEl.dataset.kind !== state.nutritionKind) location.hash = `#/nutrition?kind=${actionEl.dataset.kind}`;
          break;
        default:
          break;
      }
    } catch (error) {
      console.error(error);
      showToast(error.message || "操作失败", "error");
    }
  });

  document.addEventListener("submit", (event) => {
    if (event.target.id === "dish-form") {
      event.preventDefault();
      submitDishForm(event.target);
    } else if (event.target.id === "combo-form") {
      event.preventDefault();
      submitComboForm(event.target);
    }
  });

  document.addEventListener("input", (event) => {
    const el = event.target;
    if (el.id === "dish-search") {
      state.dishFilter.keyword = el.value;
      refreshDishRowsOnly();
    } else if (el.id === "cart-customer") {
      state.cartCustomer = el.value;
    } else if (el.id === "combo-price") {
      updateComboBuilderTotals();
    } else if (el.classList?.contains("ci-qty")) {
      const row = el.closest(".combo-item-row");
      const index = Number(row.dataset.index);
      if (state.comboDraft[index]) {
        const value = Number(el.value);
        state.comboDraft[index].quantity = Number.isInteger(value) ? value : 0;
        updateComboBuilderTotals();
      }
    }
  });

  document.addEventListener("change", (event) => {
    const el = event.target;
    if (el.classList?.contains("ci-dish")) {
      const index = Number(el.closest(".combo-item-row").dataset.index);
      if (state.comboDraft[index]) {
        state.comboDraft[index].dish_id = Number(el.value);
        updateComboBuilderTotals();
      }
    }
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && $("#modal-root").children.length) closeModal();
  });

  window.addEventListener("hashchange", handleRoute);

  // ---------------------------------------------------------------- boot
  function updateToday() {
    const now = new Date();
    const weekday = ["日", "一", "二", "三", "四", "五", "六"][now.getDay()];
    $("#today-text").textContent = `${now.getFullYear()}年${now.getMonth() + 1}月${now.getDate()}日 星期${weekday}`;
  }

  updateToday();
  checkHealth();
  if (!location.hash) location.hash = "#/dashboard";
  handleRoute();
})();
