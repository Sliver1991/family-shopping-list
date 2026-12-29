const UNTAGGED_TOKEN = "__untagged__";

const state = {
  activeTab: "list",
  shoppingList: [],
  allItems: [],
  tags: [],
  logs: [],
  translations: [],
  languages: [],
  settingsConfig: null,
  isLocal: false,
  settingsOpen: false,
  settingsTab: "config",
  settingsSenders: [],
  settingsClearSecrets: { waha_api_key: false, gemini_free_key: false, gemini_paid_key: false },
  editingLangIndex: -1,
  langDraft: null,
  logSearch: "",
  expandedLogGroups: new Set(),
  listFilterOpen: false,
  listFilterTags: new Map(),
  listFilterMode: "any",
  catalogFilterOpen: false,
  catalogFilterTags: new Map(),
  catalogFilterMode: "any",
  catalogSearch: "",
  activeItemId: null,
  lastTranslation: "",
  modalTags: [],
  lightboxImages: [],
  lightboxIndex: 0,
  quickAcIndex: -1,
  quickAcMatches: [],
  tagAcIndex: -1,
  tagAcMatches: [],
  bulkPreviewTimer: null,
  ws: null,
  wsRetryMs: 1000,
  qtyTimers: new Map(),
  dirtyQtyIds: new Set(),
};

const els = {};

function $(id) {
  return document.getElementById(id);
}

function initEls() {
  Object.assign(els, {
    themeToggle: $("theme-toggle"),
    syncStatus: $("sync-status"),
    syncDot: $("sync-dot"),
    desktopListBadge: $("desktop-list-badge"),
    mobileListBadge: $("mobile-list-badge"),
    quickAddForm: $("quick-add-form"),
    quickAddInput: $("quick-add-input"),
    quickAddAc: $("quick-add-ac"),
    listFilterToggle: $("list-filter-toggle"),
    listFilterCount: $("list-filter-count"),
    listFilterPanel: $("list-filter-panel"),
    listItemCount: $("list-item-count"),
    clearListBtn: $("clear-list-btn"),
    shoppingListContainer: $("shopping-list-container"),
    catalogSearchForm: $("catalog-search-form"),
    catalogSearchInput: $("catalog-search-input"),
    catalogCreateBtn: $("catalog-create-btn"),
    catalogFilterToggle: $("catalog-filter-toggle"),
    catalogFilterCount: $("catalog-filter-count"),
    catalogFilterPanel: $("catalog-filter-panel"),
    catalogItemCount: $("catalog-item-count"),
    catalogImportBtn: $("catalog-import-btn"),
    catalogExportBtn: $("catalog-export-btn"),
    catalogImportInput: $("catalog-import-input"),
    catalogListContainer: $("catalog-list-container"),
    bulkInput: $("bulk-input"),
    bulkPreview: $("bulk-preview"),
    bulkPreviewCount: $("bulk-preview-count"),
    bulkPreviewChips: $("bulk-preview-chips"),
    bulkDuplicateMode: $("bulk-duplicate-mode"),
    bulkClearAfter: $("bulk-clear-after"),
    bulkSubmitBtn: $("bulk-submit-btn"),
    bulkSummary: $("bulk-summary"),
    logSearchInput: $("log-search-input"),
    logCount: $("log-count"),
    logToggleAllBtn: $("log-toggle-all-btn"),
    logListContainer: $("log-list-container"),
    itemModal: $("item-modal"),
    itemModalName: $("item-modal-name"),
    itemTranslateBtn: $("item-translate-btn"),
    itemTranslationBar: $("item-translation-bar"),
    itemTranslationLang: $("item-translation-lang"),
    itemTranslationText: $("item-translation-text"),
    itemTranslationApply: $("item-translation-apply"),
    itemTranslationDismiss: $("item-translation-dismiss"),
    itemModalClose: $("item-modal-close"),
    itemModalDoneBtn: $("item-modal-done-btn"),
    itemDeletePermanentBtn: $("item-delete-permanent-btn"),
    itemSaveIndicator: $("item-save-indicator"),
    tagChipBox: $("tag-chip-box"),
    tagChipsList: $("tag-chips-list"),
    tagChipInput: $("tag-chip-input"),
    tagAcDropdown: $("tag-ac-dropdown"),
    pasteImageBtn: $("paste-image-btn"),
    imageFileInput: $("image-file-input"),
    imageDropzone: $("image-dropzone"),
    itemImageGrid: $("item-image-grid"),
    dropzoneEmpty: $("dropzone-empty"),
    uploadProgress: $("upload-progress"),
    itemModalNotes: $("item-modal-notes"),
    confirmModal: $("confirm-modal"),
    confirmTitle: $("confirm-title"),
    confirmMessage: $("confirm-message"),
    confirmCancelBtn: $("confirm-cancel-btn"),
    confirmOkBtn: $("confirm-ok-btn"),
    lightbox: $("lightbox"),
    lightboxImg: $("lightbox-img"),
    lightboxClose: $("lightbox-close"),
    lightboxPrev: $("lightbox-prev"),
    lightboxNext: $("lightbox-next"),
    lightboxCounter: $("lightbox-counter"),
    toastContainer: $("toast-container"),
    settingsBtn: $("settings-btn"),
    settingsModal: $("settings-modal"),
    settingsModalClose: $("settings-modal-close"),
    settingsCancelBtn: $("settings-cancel-btn"),
    settingsSaveConfigBtn: $("settings-save-config-btn"),
    settingsSaveIndicator: $("settings-save-indicator"),
    settingsTabConfig: $("settings-tab-config"),
    settingsTabLanguages: $("settings-tab-languages"),
    settingsPanelConfig: $("settings-panel-config"),
    settingsPanelLanguages: $("settings-panel-languages"),
    cfgWahaEnabled: $("cfg-waha-enabled"),
    cfgWahaBaseUrl: $("cfg-waha-base-url"),
    cfgWahaSession: $("cfg-waha-session"),
    cfgWahaGroupName: $("cfg-waha-group-name"),
    cfgWahaGroupId: $("cfg-waha-group-id"),
    cfgWahaApiKey: $("cfg-waha-api-key"),
    cfgWahaApiKeyStatus: $("cfg-waha-api-key-status"),
    cfgWahaApiKeyClear: $("cfg-waha-api-key-clear"),
    cfgWahaTimeout: $("cfg-waha-timeout"),
    cfgWahaListenerEnabled: $("cfg-waha-listener-enabled"),
    cfgSendersBox: $("cfg-senders-box"),
    cfgSendersList: $("cfg-senders-list"),
    cfgSendersInput: $("cfg-senders-input"),
    cfgWahaSenderIds: $("cfg-waha-sender-ids"),
    cfgWahaPollInterval: $("cfg-waha-poll-interval"),
    cfgGeminiModel: $("cfg-gemini-model"),
    cfgGeminiCustomRules: $("cfg-gemini-custom-rules"),
    cfgGeminiFreeKey: $("cfg-gemini-free-key"),
    cfgGeminiFreeKeyStatus: $("cfg-gemini-free-key-status"),
    cfgGeminiFreeKeyClear: $("cfg-gemini-free-key-clear"),
    cfgGeminiPaidKey: $("cfg-gemini-paid-key"),
    cfgGeminiPaidKeyStatus: $("cfg-gemini-paid-key-status"),
    cfgGeminiPaidKeyClear: $("cfg-gemini-paid-key-clear"),
    cfgRuntimePath: $("cfg-runtime-path"),
    langRulesList: $("lang-rules-list"),
    langDraftContainer: $("lang-draft-container"),
    langAddBtn: $("lang-add-btn"),
  });
}

// ---------------------------------------------------------------------------
// Helpers & API
// ---------------------------------------------------------------------------

function norm(str) {
  return (str || "").trim().toLowerCase();
}

function sortByName(items) {
  return [...items].sort((a, b) =>
    a.name.localeCompare(b.name, undefined, { sensitivity: "base", numeric: true })
  );
}

function showToast(message, isError = false) {
  const el = document.createElement("div");
  el.className = isError ? "toast error" : "toast";
  el.textContent = message;
  els.toastContainer.appendChild(el);
  setTimeout(() => el.remove(), isError ? 4200 : 2400);
}

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (options.json !== undefined) {
    headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(options.json);
    delete options.json;
  }
  const resp = await fetch(path, { ...options, headers });
  if (!resp.ok) {
    let detail = `Request failed (${resp.status})`;
    try {
      const data = await resp.json();
      if (data && data.detail) detail = data.detail;
    } catch {
      // ignore
    }
    throw new Error(detail);
  }
  return resp.json();
}

function itemMatchesTagFilter(item, filterMap, mode) {
  if (filterMap.size === 0) return true;
  const itemTagNorms = new Set((item.tags || []).map(norm));
  const matchesToken = (token) =>
    token === UNTAGGED_TOKEN ? itemTagNorms.size === 0 : itemTagNorms.has(norm(token));

  const includes = [];
  const excludes = [];
  for (const [token, filterState] of filterMap.entries()) {
    if (filterState === "exclude") excludes.push(token);
    else if (filterState === "include") includes.push(token);
  }

  // Negative filters always take precedence over positive filters.
  for (const token of excludes) {
    if (matchesToken(token)) return false;
  }

  if (includes.length === 0) return true;
  return mode === "all" ? includes.every(matchesToken) : includes.some(matchesToken);
}

// ---------------------------------------------------------------------------
// Theme
// ---------------------------------------------------------------------------

function initTheme() {
  const saved = localStorage.getItem("theme");
  const prefersDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  const initial = saved || (prefersDark ? "dark" : "light");
  document.documentElement.setAttribute("data-theme", initial);
  els.themeToggle.addEventListener("click", () => {
    const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", next);
    localStorage.setItem("theme", next);
  });
}

// ---------------------------------------------------------------------------
// Confirmation Dialog
// ---------------------------------------------------------------------------

let confirmResolver = null;

function askConfirm(title, message, okLabel = "Confirm") {
  els.confirmTitle.textContent = title;
  els.confirmMessage.textContent = message;
  els.confirmOkBtn.textContent = okLabel;
  els.confirmModal.classList.remove("hidden");
  return new Promise((resolve) => {
    confirmResolver = resolve;
  });
}

function closeConfirm(result) {
  els.confirmModal.classList.add("hidden");
  if (confirmResolver) {
    const fn = confirmResolver;
    confirmResolver = null;
    fn(result);
  }
}

// ---------------------------------------------------------------------------
// State Sync & WebSocket
// ---------------------------------------------------------------------------

async function refreshState() {
  try {
    const data = await api("/api/state");
    state.shoppingList = sortByName(data.shopping_list || []);
    state.allItems = sortByName(data.all_items || []);
    state.tags = data.tags || [];
    state.logs = data.logs || [];
    state.isLocal = Boolean(data.is_local);
    if (els.settingsBtn) {
      els.settingsBtn.classList.toggle("hidden", !state.isLocal);
    }
    if (!state.isLocal && state.settingsOpen) {
      closeSettingsModal();
    }
    if (Array.isArray(data.translations)) {
      state.translations = data.translations;
      updateTranslateButtonTooltip();
    }
    pruneStaleFilterTags(state.listFilterTags);
    pruneStaleFilterTags(state.catalogFilterTags);
    renderAll();
    syncOpenModalIfNeeded();
    if (
      state.settingsOpen &&
      state.settingsTab === "languages" &&
      state.editingLangIndex === -1 &&
      !state.langDraft
    ) {
      renderLanguageRules();
    }
  } catch (err) {
    showToast(err.message || "Failed to load data", true);
  }
}

function pruneStaleFilterTags(filterMap) {
  const valid = new Set(state.tags.map((t) => norm(t.name)));
  for (const token of [...filterMap.keys()]) {
    if (token !== UNTAGGED_TOKEN && !valid.has(norm(token))) {
      filterMap.delete(token);
    }
  }
}

function connectWebSocket() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  const url = `${proto}//${location.host}/ws`;
  try {
    const ws = new WebSocket(url);
    state.ws = ws;

    ws.addEventListener("open", () => {
      state.wsRetryMs = 1000;
      els.syncDot.classList.add("connected");
      els.syncStatus.title = "Live sync connected";
    });

    ws.addEventListener("message", (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (msg.type === "state_changed") {
          refreshState();
        }
      } catch {
        // ignore non-json
      }
    });

    ws.addEventListener("close", () => {
      els.syncDot.classList.remove("connected");
      els.syncStatus.title = "Reconnecting live sync...";
      const wait = state.wsRetryMs;
      state.wsRetryMs = Math.min(state.wsRetryMs * 1.5, 10000);
      setTimeout(connectWebSocket, wait);
    });

    ws.addEventListener("error", () => {
      ws.close();
    });
  } catch {
    setTimeout(connectWebSocket, state.wsRetryMs);
  }
}

// ---------------------------------------------------------------------------
// Navigation
// ---------------------------------------------------------------------------

function switchTab(tabName) {
  state.activeTab = tabName;
  document.querySelectorAll(".tab-btn, .mobile-tab-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabName);
  });
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `panel-${tabName}`);
  });
  hideQuickAddAc();
}

// ---------------------------------------------------------------------------
// Rendering helpers
// ---------------------------------------------------------------------------

function createSvg(paths, viewBox = "0 0 24 24") {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", viewBox);
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "2");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.innerHTML = paths;
  return svg;
}

function buildItemBody(item) {
  const body = document.createElement("div");
  body.className = "item-body";
  body.setAttribute("role", "button");
  body.tabIndex = 0;
  body.addEventListener("click", () => openItemModal(item.id));
  body.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      openItemModal(item.id);
    }
  });

  const nameLine = document.createElement("div");
  nameLine.className = "item-name-line";

  const nameSpan = document.createElement("span");
  nameSpan.className = "item-name";
  nameSpan.dir = "auto";
  nameSpan.textContent = item.name;
  nameLine.appendChild(nameSpan);

  const hasNotes = Boolean((item.notes || "").trim());
  const imgCount = (item.images || []).length;
  if (hasNotes || imgCount > 0) {
    const indicators = document.createElement("span");
    indicators.className = "item-indicators";
    if (hasNotes) {
      const noteInd = document.createElement("span");
      noteInd.className = "item-indicator";
      noteInd.title = "Has notes";
      noteInd.appendChild(
        createSvg(
          '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path><polyline points="14 2 14 8 20 8"></polyline><line x1="8" y1="13" x2="16" y2="13"></line>'
        )
      );
      indicators.appendChild(noteInd);
    }
    if (imgCount > 0) {
      const imgInd = document.createElement("span");
      imgInd.className = "item-indicator";
      imgInd.title = `${imgCount} photo${imgCount === 1 ? "" : "s"}`;
      imgInd.appendChild(
        createSvg(
          '<rect x="3" y="3" width="18" height="18" rx="2" ry="2"></rect><circle cx="8.5" cy="8.5" r="1.5"></circle><polyline points="21 15 16 10 5 21"></polyline>'
        )
      );
      const cnt = document.createElement("span");
      cnt.textContent = String(imgCount);
      imgInd.appendChild(cnt);
      indicators.appendChild(imgInd);
    }
    nameLine.appendChild(indicators);
  }

  body.appendChild(nameLine);

  if (item.tags && item.tags.length > 0) {
    const tagsWrap = document.createElement("div");
    tagsWrap.className = "item-tags";
    for (const tag of item.tags) {
      const pill = document.createElement("span");
      pill.className = "tag-pill";
      pill.dir = "auto";
      pill.textContent = tag;
      tagsWrap.appendChild(pill);
    }
    body.appendChild(tagsWrap);
  }

  return body;
}

function buildFilterChip(label, token, count, filterMap, onChange, { isUntagged = false } = {}) {
  const btn = document.createElement("button");
  btn.type = "button";
  const filterState = filterMap.get(token);
  if (filterState === "include") {
    btn.className = "filter-chip selected";
    btn.title = "Included — click to exclude";
    btn.setAttribute("aria-pressed", "true");
  } else if (filterState === "exclude") {
    btn.className = "filter-chip excluded";
    btn.title = "Excluded — click to clear";
    btn.setAttribute("aria-pressed", "mixed");
  } else {
    btn.className = "filter-chip";
    btn.title = "Click to include";
    btn.setAttribute("aria-pressed", "false");
  }

  if (!isUntagged) btn.dir = "auto";
  if (filterState) {
    const sign = document.createElement("span");
    sign.className = "chip-sign";
    sign.textContent = filterState === "include" ? "+" : "−";
    btn.appendChild(sign);
  }
  btn.appendChild(document.createTextNode(label));

  const cnt = document.createElement("span");
  cnt.className = "chip-count";
  cnt.textContent = String(count);
  btn.appendChild(cnt);
  btn.addEventListener("click", () => onChange("toggle", token));
  return btn;
}

function renderFilterPanel(panelEl, countEl, toggleBtn, isOpen, filterMap, mode, itemsSource, onChange) {
  toggleBtn.setAttribute("aria-expanded", String(isOpen));
  panelEl.classList.toggle("hidden", !isOpen);
  countEl.textContent = String(filterMap.size);
  countEl.classList.toggle("hidden", filterMap.size === 0);

  if (!isOpen) return;
  panelEl.innerHTML = "";

  const top = document.createElement("div");
  top.className = "filter-panel-top";

  let includeCount = 0;
  for (const v of filterMap.values()) {
    if (v === "include") includeCount += 1;
  }

  if (includeCount >= 2) {
    const toggle = document.createElement("div");
    toggle.className = "filter-mode-toggle";
    for (const opt of ["any", "all"]) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = mode === opt ? "filter-mode-btn active" : "filter-mode-btn";
      btn.textContent = opt === "any" ? "Match any" : "Match all";
      btn.addEventListener("click", () => onChange("mode", opt));
      toggle.appendChild(btn);
    }
    top.appendChild(toggle);
  } else {
    const label = document.createElement("span");
    label.className = "muted";
    label.style.fontSize = "0.84rem";
    label.textContent = "Click: include · 2nd click: exclude · 3rd: clear";
    top.appendChild(label);
  }

  if (filterMap.size > 0) {
    const clearBtn = document.createElement("button");
    clearBtn.type = "button";
    clearBtn.className = "filter-clear-link";
    clearBtn.textContent = "Clear filters";
    clearBtn.addEventListener("click", () => onChange("clear"));
    top.appendChild(clearBtn);
  }
  panelEl.appendChild(top);

  const chips = document.createElement("div");
  chips.className = "filter-chips";

  const countsByNorm = new Map();
  let untaggedCount = 0;
  for (const item of itemsSource) {
    if (!item.tags || item.tags.length === 0) {
      untaggedCount += 1;
    } else {
      for (const t of item.tags) {
        const k = norm(t);
        countsByNorm.set(k, (countsByNorm.get(k) || 0) + 1);
      }
    }
  }

  if (state.tags.length === 0 && untaggedCount === 0) {
    const empty = document.createElement("span");
    empty.className = "muted";
    empty.style.fontSize = "0.86rem";
    empty.textContent = "No tags yet. Click any item to add tags.";
    chips.appendChild(empty);
  } else {
    for (const tag of state.tags) {
      chips.appendChild(
        buildFilterChip(
          tag.name,
          tag.name,
          countsByNorm.get(norm(tag.name)) || 0,
          filterMap,
          onChange
        )
      );
    }

    chips.appendChild(
      buildFilterChip(
        "Untagged",
        UNTAGGED_TOKEN,
        untaggedCount,
        filterMap,
        onChange,
        { isUntagged: true }
      )
    );
  }

  panelEl.appendChild(chips);
}

function renderAll() {
  const totalCount = state.shoppingList.length;
  els.desktopListBadge.textContent = String(totalCount);
  els.mobileListBadge.textContent = String(totalCount);
  els.clearListBtn.disabled = totalCount === 0;
  renderShoppingList();
  renderCatalogList();
  renderLogTab();
}

// ---------------------------------------------------------------------------
// Tab 1: Shopping List
// ---------------------------------------------------------------------------

function renderShoppingList() {
  renderFilterPanel(
    els.listFilterPanel,
    els.listFilterCount,
    els.listFilterToggle,
    state.listFilterOpen,
    state.listFilterTags,
    state.listFilterMode,
    state.shoppingList,
    (action, val) => {
      if (action === "toggle") {
        const cur = state.listFilterTags.get(val);
        if (!cur) state.listFilterTags.set(val, "include");
        else if (cur === "include") state.listFilterTags.set(val, "exclude");
        else state.listFilterTags.delete(val);
      } else if (action === "mode") {
        state.listFilterMode = val;
      } else if (action === "clear") {
        state.listFilterTags.clear();
      }
      renderShoppingList();
    }
  );

  const filtered = state.shoppingList.filter((item) =>
    itemMatchesTagFilter(item, state.listFilterTags, state.listFilterMode)
  );

  const total = state.shoppingList.length;
  if (state.listFilterTags.size > 0) {
    els.listItemCount.textContent = `${filtered.length} of ${total} item${total === 1 ? "" : "s"}`;
  } else {
    els.listItemCount.textContent = `${total} item${total === 1 ? "" : "s"}`;
  }

  // Preserve focused quantity input value if user is actively typing during a background sync
  const activeEl = document.activeElement;
  const focusedItemId =
    activeEl && activeEl.classList.contains("qty-input") ? Number(activeEl.dataset.itemId) : null;
  const focusedVal = focusedItemId !== null ? activeEl.value : null;
  const selStart = focusedItemId !== null ? activeEl.selectionStart : null;
  const selEnd = focusedItemId !== null ? activeEl.selectionEnd : null;

  els.shoppingListContainer.innerHTML = "";
  if (filtered.length === 0) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    if (total === 0) {
      empty.innerHTML =
        "<h3>Your shopping list is empty</h3><p>Add an item above, quick-add from All Items, or paste a list in Bulk Add.</p>";
    } else {
      empty.innerHTML =
        "<h3>No items match this filter</h3><p>Try clearing or changing your selected tags.</p>";
    }
    els.shoppingListContainer.appendChild(empty);
    return;
  }

  for (const item of filtered) {
    const row = document.createElement("div");
    row.className = "item-row";
    row.dataset.itemId = String(item.id);
    row.appendChild(buildItemBody(item));

    const controls = document.createElement("div");
    controls.className = "item-controls";

    const qtyInput = document.createElement("input");
    qtyInput.type = "text";
    qtyInput.className = "qty-input";
    qtyInput.dir = "auto";
    qtyInput.placeholder = "Qty";
    qtyInput.setAttribute("aria-label", `Quantity for ${item.name}`);
    qtyInput.dataset.itemId = String(item.id);
    qtyInput.value =
      focusedItemId === item.id ? focusedVal : item.quantity || "";
    qtyInput.addEventListener("click", (e) => e.stopPropagation());
    qtyInput.addEventListener("input", () => {
      state.dirtyQtyIds.add(item.id);
      scheduleQtySave(item.id, qtyInput.value);
    });
    qtyInput.addEventListener("blur", () => {
      if (state.dirtyQtyIds.has(item.id)) {
        flushQtySave(item.id, qtyInput.value);
      }
    });
    qtyInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        qtyInput.blur();
      }
    });
    controls.appendChild(qtyInput);

    const trashBtn = document.createElement("button");
    trashBtn.type = "button";
    trashBtn.className = "row-action-btn trash-btn";
    trashBtn.title = `Remove ${item.name} from list`;
    trashBtn.setAttribute("aria-label", `Remove ${item.name}`);
    trashBtn.appendChild(
      createSvg(
        '<polyline points="3 6 5 6 21 6"></polyline><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"></path><path d="M10 11v6"></path><path d="M14 11v6"></path><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"></path>'
      )
    );
    trashBtn.addEventListener("click", async (e) => {
      e.stopPropagation();
      try {
        await api(`/api/shopping-list/${item.id}`, { method: "DELETE" });
        await refreshState();
      } catch (err) {
        showToast(err.message, true);
      }
    });
    controls.appendChild(trashBtn);

    row.appendChild(controls);
    els.shoppingListContainer.appendChild(row);

    if (focusedItemId === item.id) {
      qtyInput.focus();
      try {
        qtyInput.setSelectionRange(selStart, selEnd);
      } catch {
        // ignore
      }
    }
  }
}

function scheduleQtySave(itemId, value) {
  if (state.qtyTimers.has(itemId)) clearTimeout(state.qtyTimers.get(itemId));
  const timer = setTimeout(() => flushQtySave(itemId, value), 400);
  state.qtyTimers.set(itemId, timer);
}

async function flushQtySave(itemId, value) {
  if (state.qtyTimers.has(itemId)) {
    clearTimeout(state.qtyTimers.get(itemId));
    state.qtyTimers.delete(itemId);
  }
  state.dirtyQtyIds.delete(itemId);
  try {
    await api(`/api/shopping-list/${itemId}`, {
      method: "PATCH",
      json: { quantity: value },
    });
    const local = state.shoppingList.find((x) => x.id === itemId);
    if (local) local.quantity = value.trim();
  } catch (err) {
    showToast(err.message, true);
  }
}

// Quick-add autocomplete
function updateQuickAddAc() {
  const q = norm(els.quickAddInput.value);
  if (!q) {
    hideQuickAddAc();
    return;
  }
  const matches = state.allItems
    .filter((item) => norm(item.name).includes(q))
    .slice(0, 7);
  state.quickAcMatches = matches;
  state.quickAcIndex = -1;

  if (matches.length === 0) {
    hideQuickAddAc();
    return;
  }

  els.quickAddAc.innerHTML = "";
  matches.forEach((item, idx) => {
    const opt = document.createElement("button");
    opt.type = "button";
    opt.className = "ac-option";
    opt.setAttribute("role", "option");

    const nameSpan = document.createElement("span");
    nameSpan.dir = "auto";
    nameSpan.textContent = item.name;
    opt.appendChild(nameSpan);

    const meta = document.createElement("span");
    meta.className = item.in_shopping_list ? "ac-option-meta on-list" : "ac-option-meta";
    meta.textContent = item.in_shopping_list ? "On list" : "Add";
    opt.appendChild(meta);

    opt.addEventListener("pointerdown", (e) => {
      e.preventDefault();
      addShoppingItemByName(item.name, item.id);
    });
    opt.dataset.idx = String(idx);
    els.quickAddAc.appendChild(opt);
  });
  els.quickAddAc.classList.remove("hidden");
}

function hideQuickAddAc() {
  els.quickAddAc.classList.add("hidden");
  state.quickAcMatches = [];
  state.quickAcIndex = -1;
}

function highlightAc(container, index) {
  container.querySelectorAll(".ac-option").forEach((el, idx) => {
    el.classList.toggle("highlighted", idx === index);
    if (idx === index) el.scrollIntoView({ block: "nearest" });
  });
}

async function addShoppingItemByName(rawName, itemId = null) {
  const name = (rawName || "").trim();
  if (!name && itemId === null) return;
  try {
    const payload = itemId !== null ? { item_id: itemId } : { name };
    const res = await api("/api/shopping-list", { method: "POST", json: payload });
    els.quickAddInput.value = "";
    hideQuickAddAc();
    await refreshState();
    if (!res.added) {
      showToast(`"${res.item.name}" is already on the list`);
    }
  } catch (err) {
    showToast(err.message, true);
  }
}

// ---------------------------------------------------------------------------
// Tab 2: All Items (Catalog)
// ---------------------------------------------------------------------------

function renderCatalogList() {
  renderFilterPanel(
    els.catalogFilterPanel,
    els.catalogFilterCount,
    els.catalogFilterToggle,
    state.catalogFilterOpen,
    state.catalogFilterTags,
    state.catalogFilterMode,
    state.allItems,
    (action, val) => {
      if (action === "toggle") {
        const cur = state.catalogFilterTags.get(val);
        if (!cur) state.catalogFilterTags.set(val, "include");
        else if (cur === "include") state.catalogFilterTags.set(val, "exclude");
        else state.catalogFilterTags.delete(val);
      } else if (action === "mode") {
        state.catalogFilterMode = val;
      } else if (action === "clear") {
        state.catalogFilterTags.clear();
      }
      renderCatalogList();
    }
  );

  const qRaw = state.catalogSearch.trim();
  const qNorm = norm(qRaw);
  const exactExists = qNorm !== "" && state.allItems.some((item) => norm(item.name) === qNorm);
  els.catalogCreateBtn.classList.toggle("hidden", !qRaw || exactExists);

  const filtered = state.allItems.filter((item) => {
    if (qNorm && !norm(item.name).includes(qNorm)) return false;
    return itemMatchesTagFilter(item, state.catalogFilterTags, state.catalogFilterMode);
  });

  const total = state.allItems.length;
  els.catalogExportBtn.disabled = total === 0;
  if (qNorm || state.catalogFilterTags.size > 0) {
    els.catalogItemCount.textContent = `${filtered.length} of ${total} item${total === 1 ? "" : "s"}`;
  } else {
    els.catalogItemCount.textContent = `${total} item${total === 1 ? "" : "s"}`;
  }

  els.catalogListContainer.innerHTML = "";
  if (filtered.length === 0) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    if (total === 0) {
      empty.innerHTML =
        "<h3>No saved items yet</h3><p>Every item you add to the shopping list will appear here for quick adding.</p>";
    } else if (qRaw && !exactExists) {
      const h3 = document.createElement("h3");
      h3.textContent = `No match for "${qRaw}"`;
      const p = document.createElement("p");
      p.textContent = "Press the + button above to add it to All Items.";
      empty.appendChild(h3);
      empty.appendChild(p);
    } else {
      empty.innerHTML =
        "<h3>No items match this filter</h3><p>Try clearing your search or tag filter.</p>";
    }
    els.catalogListContainer.appendChild(empty);
    return;
  }

  for (const item of filtered) {
    const row = document.createElement("div");
    row.className = "item-row";
    row.dataset.itemId = String(item.id);
    row.appendChild(buildItemBody(item));

    const toggleBtn = document.createElement("button");
    toggleBtn.type = "button";
    toggleBtn.className = item.in_shopping_list
      ? "row-action-btn catalog-toggle-btn on-list"
      : "row-action-btn catalog-toggle-btn";
    toggleBtn.title = item.in_shopping_list
      ? `On list (tap to remove ${item.name})`
      : `Add ${item.name} to shopping list`;
    toggleBtn.setAttribute("aria-label", toggleBtn.title);
    toggleBtn.appendChild(
      item.in_shopping_list
        ? createSvg('<polyline points="20 6 9 17 4 12"></polyline>')
        : createSvg('<line x1="12" y1="5" x2="12" y2="19"></line><line x1="5" y1="12" x2="19" y2="12"></line>')
    );
    toggleBtn.addEventListener("click", async (e) => {
      e.stopPropagation();
      try {
        if (item.in_shopping_list) {
          await api(`/api/shopping-list/${item.id}`, { method: "DELETE" });
          showToast(`Removed "${item.name}" from list`);
        } else {
          await api("/api/shopping-list", { method: "POST", json: { item_id: item.id } });
          showToast(`Added "${item.name}" to list`);
        }
        await refreshState();
      } catch (err) {
        showToast(err.message, true);
      }
    });

    row.appendChild(toggleBtn);
    els.catalogListContainer.appendChild(row);
  }
}

// ---------------------------------------------------------------------------
// Tab 3: Bulk Add
// ---------------------------------------------------------------------------

function scheduleBulkPreview() {
  if (state.bulkPreviewTimer) clearTimeout(state.bulkPreviewTimer);
  state.bulkPreviewTimer = setTimeout(runBulkPreview, 220);
}

async function runBulkPreview() {
  const text = els.bulkInput.value;
  if (!text.trim()) {
    els.bulkPreview.classList.add("hidden");
    els.bulkPreviewChips.innerHTML = "";
    return;
  }
  try {
    const data = await api("/api/bulk/preview", { method: "POST", json: { text } });
    const items = data.items || [];
    if (items.length === 0) {
      els.bulkPreview.classList.add("hidden");
      return;
    }
    els.bulkPreviewCount.textContent = String(items.length);
    els.bulkPreviewChips.innerHTML = "";
    for (const item of items) {
      const chip = document.createElement("span");
      chip.className = "preview-chip";
      const nameSpan = document.createElement("span");
      nameSpan.dir = "auto";
      nameSpan.textContent = item.name;
      chip.appendChild(nameSpan);
      if (item.explicit_qty !== null && item.explicit_qty !== undefined) {
        const qtySpan = document.createElement("span");
        qtySpan.className = "preview-qty";
        qtySpan.textContent = `×${item.explicit_qty}`;
        chip.appendChild(qtySpan);
      }
      els.bulkPreviewChips.appendChild(chip);
    }
    els.bulkPreview.classList.remove("hidden");
  } catch {
    // ignore preview errors while typing
  }
}

async function submitBulkAdd() {
  const text = els.bulkInput.value;
  if (!text.trim()) {
    showToast("Paste or type some items first", true);
    return;
  }
  els.bulkSubmitBtn.disabled = true;
  try {
    const outcome = await api("/api/bulk/add", {
      method: "POST",
      json: {
        text,
        on_duplicate: els.bulkDuplicateMode.value,
      },
    });
    const { added, updated, skipped } = outcome.summary;
    els.bulkSummary.innerHTML = "";
    const counts = document.createElement("div");
    counts.className = "bulk-summary-counts";
    counts.textContent = `Done: ${added} added, ${updated} updated, ${skipped} skipped.`;
    els.bulkSummary.appendChild(counts);

    if (outcome.results && outcome.results.length > 0) {
      const ul = document.createElement("ul");
      ul.className = "bulk-summary-list";
      for (const r of outcome.results) {
        const li = document.createElement("li");
        li.dir = "auto";
        if (r.action === "created") {
          li.textContent = `+ Added: ${r.name}${r.quantity ? ` (${r.quantity})` : ""}`;
        } else if (r.action === "updated") {
          const prevLabel = r.previous_quantity || "(blank)";
          li.textContent = `^ Updated: ${r.name} (${prevLabel} → ${r.quantity})`;
        } else {
          li.textContent = `= Skipped: ${r.name} (already on list)`;
        }
        ul.appendChild(li);
      }
      els.bulkSummary.appendChild(ul);
    }
    els.bulkSummary.classList.remove("hidden");

    if (els.bulkClearAfter.checked) {
      els.bulkInput.value = "";
      els.bulkPreview.classList.add("hidden");
    }
    await refreshState();
  } catch (err) {
    showToast(err.message, true);
  } finally {
    els.bulkSubmitBtn.disabled = false;
  }
}

// ---------------------------------------------------------------------------
// Tab 4: Change Log (All Items history with collapsible consecutive runs)
// ---------------------------------------------------------------------------

function formatLogTimestamp(isoStr) {
  if (!isoStr) return "";
  const dt = new Date(isoStr);
  if (Number.isNaN(dt.getTime())) return isoStr;
  const now = new Date();
  const sameDay =
    dt.getFullYear() === now.getFullYear() &&
    dt.getMonth() === now.getMonth() &&
    dt.getDate() === now.getDate();
  const timePart = dt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if (sameDay) return timePart;
  const datePart = dt.toLocaleDateString([], { month: "short", day: "numeric" });
  return `${datePart}, ${timePart}`;
}

function truncateText(text, maxLen = 70) {
  const flat = String(text || "").replace(/\s+/g, " ").trim();
  if (flat.length <= maxLen) return flat;
  return `${flat.slice(0, maxLen - 1)}…`;
}

function formatLogEntry(entry) {
  const d = entry.details || {};
  switch (entry.action) {
    case "added":
      if (d.source === "bulk") {
        return { badge: "Bulk add", badgeClass: "added", summary: "Added via Bulk Add" };
      }
      if (d.source === "whatsapp") {
        return { badge: "WhatsApp", badgeClass: "added", summary: "Added from WhatsApp" };
      }
      if (d.source === "json") {
        return { badge: "JSON", badgeClass: "added", summary: "Added via JSON" };
      }
      if (d.source === "import") {
        return { badge: "Import", badgeClass: "added", summary: "Added via Import" };
      }
      return { badge: "Added", badgeClass: "added", summary: "Added to All Items" };
    case "deleted":
      return { badge: "Deleted", badgeClass: "deleted", summary: "Deleted permanently" };
    case "renamed":
      return {
        badge: "Renamed",
        badgeClass: "modified",
        summary: `"${d.old || ""}" → "${d.new || ""}"`,
      };
    case "notes_updated": {
      const next = (d.new || "").trim();
      if (!next) {
        return { badge: "Notes", badgeClass: "modified", summary: "Cleared extra info" };
      }
      return {
        badge: "Notes",
        badgeClass: "modified",
        summary: `Updated extra info: ${truncateText(next)}`,
      };
    }
    case "tags_updated": {
      const parts = [];
      if (Array.isArray(d.added) && d.added.length) {
        parts.push(`+${d.added.join(", ")}`);
      }
      if (Array.isArray(d.removed) && d.removed.length) {
        parts.push(`−${d.removed.join(", ")}`);
      }
      return {
        badge: "Tags",
        badgeClass: "modified",
        summary: parts.length ? parts.join(" · ") : "Updated tags",
      };
    }
    case "photo_added": {
      const cnt = Number(d.count || 1);
      const label = cnt === 1 ? "Uploaded photo" : `Uploaded ${cnt} photos`;
      const names = Array.isArray(d.names) && d.names.length ? ` (${d.names.join(", ")})` : "";
      return {
        badge: "Photo",
        badgeClass: "modified",
        summary: `${label}${truncateText(names, 48)}`,
      };
    }
    case "photo_removed": {
      const fname = d.original_name ? ` (${truncateText(d.original_name, 40)})` : "";
      return {
        badge: "Photo",
        badgeClass: "modified",
        summary: `Removed photo${fname}`,
      };
    }
    default:
      return { badge: entry.action || "Change", badgeClass: "modified", summary: "" };
  }
}

function groupConsecutiveLogs(entries) {
  const groups = [];
  for (const entry of entries) {
    const last = groups[groups.length - 1];
    if (last && last.item_id === entry.item_id) {
      last.entries.push(entry);
      last.key = String(entry.id); // Anchor key to oldest entry so live prepends preserve expand state
    } else {
      groups.push({
        key: String(entry.id),
        item_id: entry.item_id,
        item_name: entry.item_name,
        entries: [entry],
      });
    }
  }
  return groups;
}

function getFilteredLogGroups() {
  const qNorm = norm(state.logSearch);
  const filtered = qNorm
    ? state.logs.filter((entry) => norm(entry.item_name).includes(qNorm))
    : state.logs;
  return {
    filteredCount: filtered.length,
    groups: groupConsecutiveLogs(filtered),
  };
}

function renderLogTab() {
  const { filteredCount, groups } = getFilteredLogGroups();
  const total = state.logs.length;

  if (state.logSearch.trim()) {
    els.logCount.textContent = `${filteredCount} of ${total} entr${total === 1 ? "y" : "ies"}`;
  } else {
    els.logCount.textContent = `${total} entr${total === 1 ? "y" : "ies"}`;
  }

  const collapsibleGroups = groups.filter((g) => g.entries.length > 1);
  els.logToggleAllBtn.classList.toggle("hidden", collapsibleGroups.length === 0);
  if (collapsibleGroups.length > 0) {
    const allExpanded = collapsibleGroups.every((g) => state.expandedLogGroups.has(g.key));
    els.logToggleAllBtn.textContent = allExpanded ? "Collapse all" : "Expand all";
  }

  els.logListContainer.innerHTML = "";
  if (groups.length === 0) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    if (total === 0) {
      empty.innerHTML =
        "<h3>No changes logged yet</h3><p>Additions, edits, tags, notes, photos, and deletions in All Items will appear here.</p>";
    } else {
      empty.innerHTML =
        "<h3>No log entries match your search</h3><p>Try clearing the filter above.</p>";
    }
    els.logListContainer.appendChild(empty);
    return;
  }

  for (const group of groups) {
    if (group.entries.length === 1) {
      const entry = group.entries[0];
      const info = formatLogEntry(entry);
      const row = document.createElement("div");
      row.className = "log-row";

      const main = document.createElement("div");
      main.className = "log-main";

      const top = document.createElement("div");
      top.className = "log-top";

      const badge = document.createElement("span");
      badge.className = `log-badge ${info.badgeClass}`;
      badge.textContent = info.badge;
      top.appendChild(badge);

      const name = document.createElement("span");
      name.className = "log-item-name";
      name.dir = "auto";
      name.textContent = entry.item_name;
      top.appendChild(name);

      main.appendChild(top);

      if (info.summary) {
        const detail = document.createElement("div");
        detail.className = "log-detail";
        detail.dir = "auto";
        detail.textContent = info.summary;
        main.appendChild(detail);
      }

      row.appendChild(main);

      const time = document.createElement("span");
      time.className = "log-time";
      time.title = entry.created_at;
      time.textContent = formatLogTimestamp(entry.created_at);
      row.appendChild(time);

      els.logListContainer.appendChild(row);
    } else {
      const expanded = state.expandedLogGroups.has(group.key);
      const latest = group.entries[0];
      const latestInfo = formatLogEntry(latest);

      const card = document.createElement("div");
      card.className = expanded ? "log-group expanded" : "log-group";

      const header = document.createElement("button");
      header.type = "button";
      header.className = "log-group-header";
      header.setAttribute("aria-expanded", String(expanded));
      header.addEventListener("click", () => {
        if (state.expandedLogGroups.has(group.key)) {
          state.expandedLogGroups.delete(group.key);
        } else {
          state.expandedLogGroups.add(group.key);
        }
        renderLogTab();
      });

      const chev = createSvg('<polyline points="9 18 15 12 9 6"></polyline>');
      chev.classList.add("log-chevron");
      header.appendChild(chev);

      const main = document.createElement("div");
      main.className = "log-main";

      const top = document.createElement("div");
      top.className = "log-top";

      const name = document.createElement("span");
      name.className = "log-item-name";
      name.dir = "auto";
      name.textContent = group.item_name;
      top.appendChild(name);

      const countPill = document.createElement("span");
      countPill.className = "log-group-count";
      countPill.textContent = `${group.entries.length} changes`;
      top.appendChild(countPill);

      main.appendChild(top);

      const preview = document.createElement("div");
      preview.className = "log-detail";
      preview.dir = "auto";
      preview.textContent = `Latest: ${latestInfo.badge} — ${latestInfo.summary}`;
      main.appendChild(preview);

      header.appendChild(main);

      const time = document.createElement("span");
      time.className = "log-time";
      time.title = latest.created_at;
      time.textContent = formatLogTimestamp(latest.created_at);
      header.appendChild(time);

      card.appendChild(header);

      if (expanded) {
        const body = document.createElement("div");
        body.className = "log-group-body";
        for (const entry of group.entries) {
          const info = formatLogEntry(entry);
          const sub = document.createElement("div");
          sub.className = "log-subrow";

          const subLeft = document.createElement("div");
          subLeft.className = "log-sub-main";

          const badge = document.createElement("span");
          badge.className = `log-badge ${info.badgeClass}`;
          badge.textContent = info.badge;
          subLeft.appendChild(badge);

          const detail = document.createElement("span");
          detail.className = "log-detail";
          detail.dir = "auto";
          detail.textContent = info.summary;
          subLeft.appendChild(detail);

          sub.appendChild(subLeft);

          const stime = document.createElement("span");
          stime.className = "log-time";
          stime.title = entry.created_at;
          stime.textContent = formatLogTimestamp(entry.created_at);
          sub.appendChild(stime);

          body.appendChild(sub);
        }
        card.appendChild(body);
      }

      els.logListContainer.appendChild(card);
    }
  }
}

// ---------------------------------------------------------------------------
// Shared Item Details Modal + Gmail Tag Chips + Multi-Image Gallery
// ---------------------------------------------------------------------------

function getItemById(id) {
  return state.allItems.find((i) => i.id === id) || null;
}

function openItemModal(itemId) {
  const item = getItemById(itemId);
  if (!item) return;
  state.activeItemId = itemId;
  state.modalTags = [...(item.tags || [])];
  els.itemModalName.value = item.name;
  els.itemModalNotes.value = item.notes || "";
  els.tagChipInput.value = "";
  els.itemSaveIndicator.textContent = "";
  hideTranslationBar();
  hideTagAc();
  renderModalTagChips();
  renderModalImages(item.images || []);
  els.itemModal.classList.remove("hidden");
}

function syncOpenModalIfNeeded() {
  if (state.activeItemId === null) return;
  const item = getItemById(state.activeItemId);
  if (!item) {
    closeItemModal();
    return;
  }
  if (document.activeElement !== els.itemModalName) {
    els.itemModalName.value = item.name;
  }
  if (document.activeElement !== els.itemModalNotes) {
    els.itemModalNotes.value = item.notes || "";
  }
  if (document.activeElement !== els.tagChipInput) {
    state.modalTags = [...(item.tags || [])];
    renderModalTagChips();
  }
  renderModalImages(item.images || []);
}

async function saveItemDetails({ closeAfter = false } = {}) {
  if (state.activeItemId === null) return;
  const item = getItemById(state.activeItemId);
  if (!item) return;

  // Flush any pending tag text when closing/saving
  if (closeAfter && els.tagChipInput.value.trim()) {
    await commitTagTokens(els.tagChipInput.value);
    els.tagChipInput.value = "";
  }

  const newName = els.itemModalName.value.trim();
  const newNotes = els.itemModalNotes.value;
  if (!newName) {
    showToast("Item name cannot be empty", true);
    els.itemModalName.value = item.name;
    return;
  }

  const changedName = newName !== item.name;
  const changedNotes = newNotes !== (item.notes || "");

  if (changedName || changedNotes) {
    try {
      els.itemSaveIndicator.textContent = "Saving...";
      const updated = await api(`/api/items/${state.activeItemId}`, {
        method: "PATCH",
        json: { name: newName, notes: newNotes },
      });
      els.itemSaveIndicator.textContent = "Saved";
      // Update local cache quickly
      const idx = state.allItems.findIndex((x) => x.id === updated.id);
      if (idx >= 0) state.allItems[idx] = updated;
      await refreshState();
    } catch (err) {
      els.itemSaveIndicator.textContent = "";
      showToast(err.message, true);
      return;
    }
  }

  if (closeAfter) closeItemModal();
}

function closeItemModal() {
  state.activeItemId = null;
  hideTranslationBar();
  hideTagAc();
  els.itemModal.classList.add("hidden");
}

function hideTranslationBar() {
  state.lastTranslation = "";
  els.itemTranslationBar.classList.add("hidden");
  els.itemTranslationLang.textContent = "";
  els.itemTranslationText.textContent = "";
}

async function translateActiveItemName() {
  const text = els.itemModalName.value.trim();
  if (!text) return;
  els.itemTranslateBtn.disabled = true;
  try {
    const res = await api("/api/translate", {
      method: "POST",
      json: { text },
    });
    if (!res.translated || res.translated.trim().toLowerCase() === text.toLowerCase()) {
      showToast("Translation unavailable or unchanged");
      hideTranslationBar();
      return;
    }
    state.lastTranslation = res.translated;
    const srcLabel = res.source_short || res.source_lang.toUpperCase();
    const dstLabel = res.target_short || res.target_lang.toUpperCase();
    els.itemTranslationLang.textContent = `${srcLabel} → ${dstLabel}`;
    els.itemTranslationText.textContent = res.translated;
    els.itemTranslationBar.classList.remove("hidden");
  } catch (err) {
    showToast(err.message || "Translation failed", true);
  } finally {
    els.itemTranslateBtn.disabled = false;
  }
}

// Gmail-style Tag Chips
function renderModalTagChips() {
  els.tagChipsList.innerHTML = "";
  state.modalTags.forEach((tag, idx) => {
    const chip = document.createElement("span");
    chip.className = "tag-chip";

    const text = document.createElement("span");
    text.className = "tag-chip-text";
    text.dir = "auto";
    text.textContent = tag;
    chip.appendChild(text);

    const rm = document.createElement("button");
    rm.type = "button";
    rm.className = "tag-chip-remove";
    rm.setAttribute("aria-label", `Remove tag ${tag}`);
    rm.textContent = "×";
    rm.addEventListener("click", (e) => {
      e.stopPropagation();
      state.modalTags.splice(idx, 1);
      renderModalTagChips();
      persistModalTags();
    });
    chip.appendChild(rm);

    els.tagChipsList.appendChild(chip);
  });
}

async function commitTagTokens(rawText) {
  const parts = String(rawText).split(",");
  let changed = false;
  const existingNorms = new Set(state.modalTags.map(norm));
  for (const part of parts) {
    const cleaned = part.trim();
    if (!cleaned) continue;
    const tnorm = norm(cleaned);
    if (existingNorms.has(tnorm)) continue;
    // Reuse existing canonical tag casing if present
    const known = state.tags.find((t) => norm(t.name) === tnorm);
    state.modalTags.push(known ? known.name : cleaned);
    existingNorms.add(tnorm);
    changed = true;
  }
  if (changed) {
    renderModalTagChips();
    await persistModalTags();
  }
}

async function persistModalTags() {
  if (state.activeItemId === null) return;
  try {
    els.itemSaveIndicator.textContent = "Saving...";
    await api(`/api/items/${state.activeItemId}`, {
      method: "PATCH",
      json: { tags: state.modalTags },
    });
    els.itemSaveIndicator.textContent = "Saved";
    await refreshState();
  } catch (err) {
    els.itemSaveIndicator.textContent = "";
    showToast(err.message, true);
  }
}

function updateTagAc() {
  const raw = els.tagChipInput.value;
  const q = norm(raw);
  const already = new Set(state.modalTags.map(norm));
  const matches = state.tags
    .filter((t) => !already.has(norm(t.name)))
    .filter((t) => !q || norm(t.name).includes(q))
    .slice(0, 8);

  state.tagAcMatches = matches;
  state.tagAcIndex = -1;

  if (matches.length === 0) {
    hideTagAc();
    return;
  }

  els.tagAcDropdown.innerHTML = "";
  matches.forEach((tag) => {
    const opt = document.createElement("button");
    opt.type = "button";
    opt.className = "ac-option";
    opt.setAttribute("role", "option");

    const nameSpan = document.createElement("span");
    nameSpan.dir = "auto";
    nameSpan.textContent = tag.name;
    opt.appendChild(nameSpan);

    const meta = document.createElement("span");
    meta.className = "ac-option-meta";
    meta.textContent = `${tag.count}`;
    opt.appendChild(meta);

    opt.addEventListener("pointerdown", async (e) => {
      e.preventDefault();
      els.tagChipInput.value = "";
      hideTagAc();
      await commitTagTokens(tag.name);
      els.tagChipInput.focus();
    });
    els.tagAcDropdown.appendChild(opt);
  });
  els.tagAcDropdown.classList.remove("hidden");
}

function hideTagAc() {
  els.tagAcDropdown.classList.add("hidden");
  state.tagAcMatches = [];
  state.tagAcIndex = -1;
}

// Images Gallery & Lightbox
function renderModalImages(images) {
  els.itemImageGrid.innerHTML = "";
  els.dropzoneEmpty.classList.toggle("hidden", images.length > 0);

  images.forEach((img, idx) => {
    const card = document.createElement("div");
    card.className = "image-thumb-card";
    card.addEventListener("click", () => openLightbox(images, idx));

    const el = document.createElement("img");
    el.src = img.url;
    el.alt = img.original_name || "Item photo";
    el.loading = "lazy";
    card.appendChild(el);

    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "image-delete-btn";
    delBtn.setAttribute("aria-label", "Delete photo");
    delBtn.textContent = "×";
    delBtn.addEventListener("click", async (e) => {
      e.stopPropagation();
      try {
        await api(`/api/images/${img.id}`, { method: "DELETE" });
        await refreshState();
      } catch (err) {
        showToast(err.message, true);
      }
    });
    card.appendChild(delBtn);

    els.itemImageGrid.appendChild(card);
  });
}

async function uploadImages(fileList) {
  if (state.activeItemId === null || !fileList || fileList.length === 0) return;
  const form = new FormData();
  for (const file of fileList) {
    form.append("files", file);
  }
  els.uploadProgress.classList.remove("hidden");
  try {
    const updated = await api(`/api/items/${state.activeItemId}/images`, {
      method: "POST",
      body: form,
    });
    renderModalImages(updated.images || []);
    await refreshState();
    return true;
  } catch (err) {
    showToast(err.message, true);
    return false;
  } finally {
    els.uploadProgress.classList.add("hidden");
    els.imageFileInput.value = "";
  }
}

async function uploadFromClipboard() {
  if (state.activeItemId === null) return;
  if (!navigator.clipboard || typeof navigator.clipboard.read !== "function") {
    showToast("Clipboard reading isn't supported here — try pasting (Ctrl+V)", true);
    return;
  }

  const preferredTypes = ["image/png", "image/jpeg", "image/webp", "image/gif"];
  els.pasteImageBtn.disabled = true;
  try {
    const items = await navigator.clipboard.read();
    const imageFiles = [];
    for (const item of items) {
      const types = Array.from(item.types || []);
      let imgType = preferredTypes.find((t) => types.includes(t));
      if (!imgType) {
        imgType = types.find((t) => t.startsWith("image/") && t !== "image/svg+xml");
      }
      if (!imgType) continue;
      const blob = await item.getType(imgType);
      const ext = imgType.split("/")[1] || "png";
      imageFiles.push(new File([blob], `clipboard-${Date.now()}.${ext}`, { type: imgType }));
    }

    if (imageFiles.length === 0) {
      showToast("No image found in clipboard");
      return;
    }

    const ok = await uploadImages(imageFiles);
    if (ok) {
      showToast(
        imageFiles.length === 1
          ? "Uploaded image from clipboard"
          : `Uploaded ${imageFiles.length} images from clipboard`
      );
    }
  } catch (err) {
    if (err && (err.name === "NotAllowedError" || err.name === "SecurityError")) {
      showToast("Clipboard access denied — allow permission or press Ctrl+V", true);
    } else {
      showToast((err && err.message) || "Could not read clipboard", true);
    }
  } finally {
    els.pasteImageBtn.disabled = false;
  }
}

function openLightbox(images, index) {
  state.lightboxImages = images;
  state.lightboxIndex = index;
  updateLightbox();
  els.lightbox.classList.remove("hidden");
}

function updateLightbox() {
  const imgs = state.lightboxImages;
  if (!imgs.length) return;
  const current = imgs[state.lightboxIndex];
  els.lightboxImg.src = current.url;
  els.lightboxCounter.textContent = `${state.lightboxIndex + 1} / ${imgs.length}`;
  els.lightboxPrev.classList.toggle("hidden", imgs.length <= 1);
  els.lightboxNext.classList.toggle("hidden", imgs.length <= 1);
}

function closeLightbox() {
  els.lightbox.classList.add("hidden");
  els.lightboxImg.src = "";
}

function stepLightbox(delta) {
  const len = state.lightboxImages.length;
  if (len <= 1) return;
  state.lightboxIndex = (state.lightboxIndex + delta + len) % len;
  updateLightbox();
}

// ---------------------------------------------------------------------------
// Settings Modal (Config + Languages)
// ---------------------------------------------------------------------------

function getLangInfo(code) {
  const target = (code || "").toLowerCase();
  return state.languages.find((l) => l.code.toLowerCase() === target) || null;
}

function langShort(code) {
  const info = getLangInfo(code);
  return info ? info.short : (code || "").toUpperCase();
}

function langName(code) {
  const info = getLangInfo(code);
  return info ? info.name : code;
}

function updateTranslateButtonTooltip() {
  if (!els.itemTranslateBtn) return;
  if (!state.translations || state.translations.length === 0) {
    els.itemTranslateBtn.title = "Translate item name (configure rules in Settings → Languages)";
    return;
  }
  const summary = state.translations
    .map((r) => `${langShort(r.source)}→${langShort(r.target)}`)
    .join(", ");
  els.itemTranslateBtn.title = `Translate item name (${summary})`;
}

function applySecretStatus(statusEl, clearBtnEl, statusObj, isClearing) {
  const inFile = Boolean(statusObj && statusObj.configured_in_file);
  const inEnv = Boolean(statusObj && statusObj.configured_in_env);
  if (isClearing) {
    statusEl.textContent = "Will clear";
    statusEl.className = "secret-status clearing";
    clearBtnEl.textContent = "Undo";
    clearBtnEl.classList.remove("hidden");
    return;
  }
  if (inFile && inEnv) {
    statusEl.textContent = "Saved + env";
    statusEl.className = "secret-status active";
    clearBtnEl.textContent = "Clear";
    clearBtnEl.classList.remove("hidden");
  } else if (inFile) {
    statusEl.textContent = "Saved in config";
    statusEl.className = "secret-status active";
    clearBtnEl.textContent = "Clear";
    clearBtnEl.classList.remove("hidden");
  } else if (inEnv) {
    statusEl.textContent = "From env";
    statusEl.className = "secret-status active";
    clearBtnEl.classList.add("hidden");
  } else {
    statusEl.textContent = "Not set";
    statusEl.className = "secret-status";
    clearBtnEl.classList.add("hidden");
  }
}

function renderSenderChips() {
  els.cfgSendersList.innerHTML = "";
  state.settingsSenders.forEach((name, idx) => {
    const chip = document.createElement("span");
    chip.className = "tag-chip";

    const text = document.createElement("span");
    text.className = "tag-chip-text";
    text.dir = "auto";
    text.textContent = name;
    chip.appendChild(text);

    const rm = document.createElement("button");
    rm.type = "button";
    rm.className = "tag-chip-remove";
    rm.setAttribute("aria-label", `Remove contact ${name}`);
    rm.textContent = "×";
    rm.addEventListener("click", (e) => {
      e.stopPropagation();
      state.settingsSenders.splice(idx, 1);
      renderSenderChips();
    });
    chip.appendChild(rm);

    els.cfgSendersList.appendChild(chip);
  });
}

function commitSenderTokens(rawText) {
  const parts = String(rawText).split(",");
  let changed = false;
  const existing = new Set(state.settingsSenders.map(norm));
  for (const part of parts) {
    const cleaned = part.trim();
    if (!cleaned) continue;
    const key = norm(cleaned);
    if (existing.has(key)) continue;
    state.settingsSenders.push(cleaned);
    existing.add(key);
    changed = true;
  }
  if (changed) renderSenderChips();
}

function populateSettingsUI(data) {
  state.settingsConfig = data.config;
  state.translations = Array.isArray(data.translations) ? data.translations : [];
  state.languages = Array.isArray(data.languages) ? data.languages : [];
  state.settingsClearSecrets = { waha_api_key: false, gemini_free_key: false, gemini_paid_key: false };

  const w = data.config.waha;
  const g = data.config.gemini;

  els.cfgWahaEnabled.checked = Boolean(w.enabled);
  els.cfgWahaBaseUrl.value = w.base_url || "";
  els.cfgWahaSession.value = w.session || "";
  els.cfgWahaGroupName.value = w.group_name || "";
  els.cfgWahaGroupId.value = w.group_id || "";
  els.cfgWahaApiKey.value = "";
  els.cfgWahaTimeout.value = String(w.timeout ?? 15);
  els.cfgWahaListenerEnabled.checked = Boolean(w.listener_enabled);
  state.settingsSenders = Array.isArray(w.sender_names) ? [...w.sender_names] : [];
  els.cfgSendersInput.value = "";
  renderSenderChips();
  els.cfgWahaSenderIds.value = Array.isArray(w.sender_ids) ? w.sender_ids.join(", ") : "";
  els.cfgWahaPollInterval.value = String(w.poll_interval_seconds ?? 5);

  els.cfgGeminiModel.value = g.model || "";
  els.cfgGeminiCustomRules.value = g.custom_rules || "";
  els.cfgGeminiFreeKey.value = "";
  els.cfgGeminiPaidKey.value = "";

  applySecretStatus(els.cfgWahaApiKeyStatus, els.cfgWahaApiKeyClear, w.api_key_status, false);
  applySecretStatus(els.cfgGeminiFreeKeyStatus, els.cfgGeminiFreeKeyClear, g.free_api_key_status, false);
  applySecretStatus(els.cfgGeminiPaidKeyStatus, els.cfgGeminiPaidKeyClear, g.paid_api_key_status, false);

  if (data.runtime && data.runtime.config_path) {
    els.cfgRuntimePath.textContent = data.runtime.config_path;
  }

  updateTranslateButtonTooltip();
  renderLanguageRules();
}

function switchSettingsTab(tabName) {
  state.settingsTab = tabName;
  state.editingLangIndex = -1;
  state.langDraft = null;

  const isConfig = tabName === "config";
  els.settingsTabConfig.classList.toggle("active", isConfig);
  els.settingsTabConfig.setAttribute("aria-selected", String(isConfig));
  els.settingsTabLanguages.classList.toggle("active", !isConfig);
  els.settingsTabLanguages.setAttribute("aria-selected", String(!isConfig));

  els.settingsPanelConfig.classList.toggle("active", isConfig);
  els.settingsPanelLanguages.classList.toggle("active", !isConfig);
  els.settingsSaveConfigBtn.classList.toggle("hidden", !isConfig);
  els.settingsSaveIndicator.textContent = "";

  if (!isConfig) renderLanguageRules();
}

async function openSettingsModal() {
  if (!state.isLocal) return;
  state.settingsOpen = true;
  state.editingLangIndex = -1;
  state.langDraft = null;
  els.settingsSaveIndicator.textContent = "Loading...";
  els.settingsModal.classList.remove("hidden");
  switchSettingsTab(state.settingsTab);
  try {
    const data = await api("/api/settings");
    populateSettingsUI(data);
    els.settingsSaveIndicator.textContent = "";
  } catch (err) {
    els.settingsSaveIndicator.textContent = "";
    showToast(err.message || "Failed to load settings", true);
  }
}

function closeSettingsModal() {
  state.settingsOpen = false;
  state.editingLangIndex = -1;
  state.langDraft = null;
  els.settingsModal.classList.add("hidden");
}

async function saveSettingsConfig() {
  if (els.cfgSendersInput.value.trim()) {
    commitSenderTokens(els.cfgSendersInput.value);
    els.cfgSendersInput.value = "";
  }
  const senderIds = els.cfgWahaSenderIds.value
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);

  const timeoutNum = Number(els.cfgWahaTimeout.value || 15);
  const pollNum = Number(els.cfgWahaPollInterval.value || 5);

  const payload = {
    waha: {
      enabled: els.cfgWahaEnabled.checked,
      listener_enabled: els.cfgWahaListenerEnabled.checked,
      base_url: els.cfgWahaBaseUrl.value.trim(),
      session: els.cfgWahaSession.value.trim(),
      group_name: els.cfgWahaGroupName.value.trim(),
      group_id: els.cfgWahaGroupId.value.trim(),
      sender_names: [...state.settingsSenders],
      sender_ids: senderIds,
      timeout: timeoutNum,
      poll_interval_seconds: pollNum,
      clear_api_key: state.settingsClearSecrets.waha_api_key,
    },
    gemini: {
      model: els.cfgGeminiModel.value.trim(),
      custom_rules: els.cfgGeminiCustomRules.value,
      clear_free_api_key: state.settingsClearSecrets.gemini_free_key,
      clear_paid_api_key: state.settingsClearSecrets.gemini_paid_key,
    },
  };
  if (els.cfgWahaApiKey.value.trim()) payload.waha.api_key = els.cfgWahaApiKey.value.trim();
  if (els.cfgGeminiFreeKey.value.trim()) payload.gemini.free_api_key = els.cfgGeminiFreeKey.value.trim();
  if (els.cfgGeminiPaidKey.value.trim()) payload.gemini.paid_api_key = els.cfgGeminiPaidKey.value.trim();

  els.settingsSaveConfigBtn.disabled = true;
  els.settingsSaveIndicator.textContent = "Saving...";
  try {
    const data = await api("/api/settings/config", { method: "PUT", json: payload });
    populateSettingsUI(data);
    els.settingsSaveIndicator.textContent = "Saved";
    showToast("Settings saved");
  } catch (err) {
    els.settingsSaveIndicator.textContent = "";
    showToast(err.message || "Failed to save settings", true);
  } finally {
    els.settingsSaveConfigBtn.disabled = false;
  }
}

async function saveLanguageRules(nextRules, successMsg = "Languages saved") {
  els.settingsSaveIndicator.textContent = "Saving...";
  try {
    const data = await api("/api/settings/languages", {
      method: "PUT",
      json: { translations: nextRules },
    });
    state.translations = Array.isArray(data.translations) ? data.translations : [];
    state.languages = Array.isArray(data.languages) ? data.languages : state.languages;
    state.editingLangIndex = -1;
    state.langDraft = null;
    updateTranslateButtonTooltip();
    renderLanguageRules();
    els.settingsSaveIndicator.textContent = "Saved";
    if (successMsg) showToast(successMsg);
    return true;
  } catch (err) {
    els.settingsSaveIndicator.textContent = "";
    showToast(err.message || "Could not save languages", true);
    return false;
  }
}

function createLangCombobox({
  languages,
  excludeCodes = [],
  initialCode = "",
  placeholder = "Type to filter...",
  autoOpen = false,
  autoFocus = false,
  onSelect,
  onCancel,
}) {
  const excluded = new Set(excludeCodes.map((c) => (c || "").toLowerCase()));
  const wrap = document.createElement("div");
  wrap.className = "lang-combobox";

  const input = document.createElement("input");
  input.type = "text";
  input.className = "lang-combo-input";
  input.placeholder = placeholder;
  input.autocomplete = "off";
  input.setAttribute("aria-label", placeholder);
  const initialInfo = initialCode ? languages.find((l) => l.code === initialCode) : null;
  if (initialInfo && !autoFocus) {
    input.value = `${initialInfo.short} (${initialInfo.name})`;
  }
  wrap.appendChild(input);

  const dropdown = document.createElement("div");
  dropdown.className = "lang-dropdown hidden";
  dropdown.setAttribute("role", "listbox");
  wrap.appendChild(dropdown);

  let filtered = [];
  let highlightIdx = -1;
  let picked = false;

  const closeDropdown = () => {
    dropdown.classList.add("hidden");
    highlightIdx = -1;
  };

  const renderOptions = (query) => {
    const q = (query || "").trim().toLowerCase();
    filtered = languages.filter((lang) => {
      if (excluded.has(lang.code.toLowerCase())) return false;
      if (!q) return true;
      return (
        lang.name.toLowerCase().includes(q) ||
        lang.short.toLowerCase().includes(q) ||
        lang.code.toLowerCase().includes(q)
      );
    });
    highlightIdx = filtered.length > 0 ? 0 : -1;
    dropdown.innerHTML = "";
    if (filtered.length === 0) {
      const empty = document.createElement("div");
      empty.className = "lang-dropdown-empty";
      empty.textContent = "No matching language";
      dropdown.appendChild(empty);
    } else {
      filtered.slice(0, 80).forEach((lang, idx) => {
        const opt = document.createElement("button");
        opt.type = "button";
        opt.className = idx === highlightIdx ? "ac-option highlighted" : "ac-option";
        opt.setAttribute("role", "option");

        const nameSpan = document.createElement("span");
        nameSpan.textContent = lang.name;
        opt.appendChild(nameSpan);

        const meta = document.createElement("span");
        meta.className = "ac-option-meta";
        meta.textContent = lang.short;
        opt.appendChild(meta);

        opt.addEventListener("pointerdown", (e) => {
          e.preventDefault();
          picked = true;
          input.value = `${lang.short} (${lang.name})`;
          closeDropdown();
          onSelect(lang);
        });
        dropdown.appendChild(opt);
      });
    }
    dropdown.classList.remove("hidden");
  };

  input.addEventListener("focus", () => {
    input.select();
    renderOptions(autoFocus ? input.value : "");
  });
  input.addEventListener("input", () => {
    renderOptions(input.value);
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      if (dropdown.classList.contains("hidden")) renderOptions(input.value);
      const maxIdx = Math.min(filtered.length, 80) - 1;
      highlightIdx = Math.min(highlightIdx + 1, maxIdx);
      highlightAc(dropdown, highlightIdx);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      highlightIdx = Math.max(highlightIdx - 1, 0);
      highlightAc(dropdown, highlightIdx);
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (highlightIdx >= 0 && filtered[highlightIdx]) {
        const chosen = filtered[highlightIdx];
        picked = true;
        input.value = `${chosen.short} (${chosen.name})`;
        closeDropdown();
        onSelect(chosen);
      }
    } else if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      closeDropdown();
      if (onCancel) onCancel();
    }
  });
  input.addEventListener("blur", () => {
    setTimeout(() => {
      if (picked) return;
      closeDropdown();
      if (onCancel) onCancel();
    }, 140);
  });

  if (autoOpen) {
    renderOptions("");
  }
  if (autoFocus) {
    setTimeout(() => input.focus(), 0);
  }
  return wrap;
}

function renderLanguageRules() {
  els.langRulesList.innerHTML = "";
  const usedSources = new Set(state.translations.map((r) => r.source.toLowerCase()));

  state.translations.forEach((rule, idx) => {
    const row = document.createElement("div");
    row.className = "lang-rule-row";

    // Left delete × button
    const delBtn = document.createElement("button");
    delBtn.type = "button";
    delBtn.className = "lang-delete-btn";
    delBtn.title = `Delete ${langName(rule.source)} → ${langName(rule.target)}`;
    delBtn.setAttribute("aria-label", `Delete ${langName(rule.source)} translation rule`);
    delBtn.textContent = "×";
    delBtn.addEventListener("click", async () => {
      const next = state.translations.filter((_, i) => i !== idx);
      await saveLanguageRules(next, `Removed ${langShort(rule.source)} → ${langShort(rule.target)}`);
    });
    row.appendChild(delBtn);

    // Source pill
    const srcPill = document.createElement("span");
    srcPill.className = "lang-source-pill";
    srcPill.textContent = langShort(rule.source);
    srcPill.title = langName(rule.source);
    row.appendChild(srcPill);

    const arrow = document.createElement("span");
    arrow.className = "lang-arrow";
    arrow.textContent = "→";
    arrow.setAttribute("aria-hidden", "true");
    row.appendChild(arrow);

    // Target clickable button or active searchable dropdown
    if (state.editingLangIndex === idx) {
      const combo = createLangCombobox({
        languages: state.languages,
        excludeCodes: [rule.source],
        initialCode: rule.target,
        placeholder: `Filter target language...`,
        autoOpen: true,
        autoFocus: true,
        onSelect: async (lang) => {
          if (lang.code === rule.target) {
            state.editingLangIndex = -1;
            renderLanguageRules();
            return;
          }
          const next = state.translations.map((r, i) =>
            i === idx ? { source: r.source, target: lang.code } : r
          );
          await saveLanguageRules(next, `Updated ${langShort(rule.source)} → ${lang.short}`);
        },
        onCancel: () => {
          if (state.editingLangIndex === idx) {
            state.editingLangIndex = -1;
            renderLanguageRules();
          }
        },
      });
      row.appendChild(combo);
    } else {
      const targetBtn = document.createElement("button");
      targetBtn.type = "button";
      targetBtn.className = "lang-target-btn";
      targetBtn.title = `Click to change target language (${langName(rule.target)})`;
      targetBtn.setAttribute(
        "aria-label",
        `Change target language for ${langName(rule.source)}, currently ${langName(rule.target)}`
      );

      const tLabel = document.createElement("span");
      tLabel.textContent = langShort(rule.target);
      targetBtn.appendChild(tLabel);

      const caret = document.createElement("span");
      caret.className = "lang-caret";
      caret.textContent = "▾";
      caret.setAttribute("aria-hidden", "true");
      targetBtn.appendChild(caret);

      targetBtn.addEventListener("click", () => {
        state.langDraft = null;
        state.editingLangIndex = idx;
        renderLanguageRules();
      });
      row.appendChild(targetBtn);
    }

    els.langRulesList.appendChild(row);
  });

  if (state.translations.length === 0) {
    const empty = document.createElement("div");
    empty.className = "settings-hint muted";
    empty.textContent = 'No translation rules yet. Click "Add translation" below to add one.';
    els.langRulesList.appendChild(empty);
  }

  // Draft row (Add translation)
  els.langDraftContainer.innerHTML = "";
  if (state.langDraft) {
    els.langDraftContainer.classList.remove("hidden");

    const cancelBtn = document.createElement("button");
    cancelBtn.type = "button";
    cancelBtn.className = "lang-delete-btn";
    cancelBtn.title = "Cancel new translation";
    cancelBtn.setAttribute("aria-label", "Cancel new translation");
    cancelBtn.textContent = "×";
    cancelBtn.addEventListener("click", () => {
      state.langDraft = null;
      renderLanguageRules();
    });
    els.langDraftContainer.appendChild(cancelBtn);

    const srcCombo = createLangCombobox({
      languages: state.languages,
      excludeCodes: [...usedSources],
      initialCode: state.langDraft.source,
      placeholder: "From language...",
      autoFocus: !state.langDraft.source,
      onSelect: (lang) => {
        state.langDraft.source = lang.code;
        if (state.langDraft.target === lang.code) {
          state.langDraft.target = "";
        }
        renderLanguageRules();
      },
    });
    els.langDraftContainer.appendChild(srcCombo);

    const arrow = document.createElement("span");
    arrow.className = "lang-arrow";
    arrow.textContent = "→";
    arrow.setAttribute("aria-hidden", "true");
    els.langDraftContainer.appendChild(arrow);

    const dstExclude = state.langDraft.source ? [state.langDraft.source] : [];
    const dstCombo = createLangCombobox({
      languages: state.languages,
      excludeCodes: dstExclude,
      initialCode: state.langDraft.target,
      placeholder: "To language...",
      autoFocus: Boolean(state.langDraft.source && !state.langDraft.target),
      onSelect: (lang) => {
        state.langDraft.target = lang.code;
        applyBtn.disabled = !(state.langDraft.source && state.langDraft.target);
      },
    });
    els.langDraftContainer.appendChild(dstCombo);

    const applyBtn = document.createElement("button");
    applyBtn.type = "button";
    applyBtn.id = "lang-draft-apply-btn";
    applyBtn.className = "btn btn-primary btn-sm lang-draft-apply";
    applyBtn.textContent = "Apply";
    applyBtn.disabled = !(state.langDraft.source && state.langDraft.target);
    applyBtn.addEventListener("click", async () => {
      if (!state.langDraft || !state.langDraft.source || !state.langDraft.target) return;
      const next = [
        ...state.translations,
        { source: state.langDraft.source, target: state.langDraft.target },
      ];
      await saveLanguageRules(
        next,
        `Added ${langShort(state.langDraft.source)} → ${langShort(state.langDraft.target)}`
      );
    });
    els.langDraftContainer.appendChild(applyBtn);
  } else {
    els.langDraftContainer.classList.add("hidden");
  }

  const remainingSources = state.languages.filter(
    (lang) => !usedSources.has(lang.code.toLowerCase())
  );
  els.langAddBtn.disabled = Boolean(state.langDraft) || remainingSources.length === 0;
}

// ---------------------------------------------------------------------------
// Wire Events
// ---------------------------------------------------------------------------

function bindEvents() {
  // Tab switching
  document.querySelectorAll(".tab-btn, .mobile-tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  // Tab 1: Quick add
  els.quickAddForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (state.quickAcIndex >= 0 && state.quickAcMatches[state.quickAcIndex]) {
      const picked = state.quickAcMatches[state.quickAcIndex];
      await addShoppingItemByName(picked.name, picked.id);
    } else {
      await addShoppingItemByName(els.quickAddInput.value);
    }
  });
  els.quickAddInput.addEventListener("input", updateQuickAddAc);
  els.quickAddInput.addEventListener("blur", () => setTimeout(hideQuickAddAc, 120));
  els.quickAddInput.addEventListener("keydown", (e) => {
    if (els.quickAddAc.classList.contains("hidden")) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      state.quickAcIndex = Math.min(state.quickAcIndex + 1, state.quickAcMatches.length - 1);
      highlightAc(els.quickAddAc, state.quickAcIndex);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      state.quickAcIndex = Math.max(state.quickAcIndex - 1, -1);
      highlightAc(els.quickAddAc, state.quickAcIndex);
    } else if (e.key === "Escape") {
      hideQuickAddAc();
    }
  });

  // Tab 1: Filter & Clear
  els.listFilterToggle.addEventListener("click", () => {
    state.listFilterOpen = !state.listFilterOpen;
    renderShoppingList();
  });
  els.clearListBtn.addEventListener("click", async () => {
    const ok = await askConfirm(
      "Clear shopping list?",
      "All items will be removed from the active shopping list. Your saved items, tags, photos, and notes will stay in All Items.",
      "Clear List"
    );
    if (!ok) return;
    try {
      await api("/api/shopping-list/clear", { method: "POST" });
      await refreshState();
      showToast("Shopping list cleared");
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // Tab 2: Catalog search / create / filter
  els.catalogSearchInput.addEventListener("input", () => {
    state.catalogSearch = els.catalogSearchInput.value;
    renderCatalogList();
  });
  els.catalogSearchForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const name = els.catalogSearchInput.value.trim();
    if (!name) return;
    try {
      const res = await api("/api/items", { method: "POST", json: { name } });
      els.catalogSearchInput.value = "";
      state.catalogSearch = "";
      await refreshState();
      showToast(res.created ? `Added "${res.item.name}" to All Items` : `"${res.item.name}" already exists`);
    } catch (err) {
      showToast(err.message, true);
    }
  });
  els.catalogFilterToggle.addEventListener("click", () => {
    state.catalogFilterOpen = !state.catalogFilterOpen;
    renderCatalogList();
  });
  els.catalogExportBtn.addEventListener("click", async () => {
    els.catalogExportBtn.disabled = true;
    try {
      const resp = await fetch("/api/items/export");
      if (!resp.ok) throw new Error(`Export failed (${resp.status})`);
      const blob = await resp.blob();
      const cd = resp.headers.get("Content-Disposition") || "";
      const match = cd.match(/filename="([^"]+)"/i);
      const filename = match ? match[1] : "shopping-items.zip";
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      showToast(`Exported ${state.allItems.length} item${state.allItems.length === 1 ? "" : "s"}`);
    } catch (err) {
      showToast(err.message || "Export failed", true);
    } finally {
      els.catalogExportBtn.disabled = state.allItems.length === 0;
    }
  });
  els.catalogImportBtn.addEventListener("click", () => els.catalogImportInput.click());
  els.catalogImportInput.addEventListener("change", async () => {
    const file = els.catalogImportInput.files?.[0];
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    els.catalogImportBtn.disabled = true;
    try {
      const res = await api("/api/items/import", { method: "POST", body: form });
      const { added, updated, images_added } = res.summary;
      await refreshState();
      if (!added && !updated && !images_added) {
        showToast("All items already up to date");
      } else {
        const parts = [];
        if (added) parts.push(`+${added} new`);
        if (updated) parts.push(`${updated} updated`);
        if (images_added) parts.push(`${images_added} photo${images_added === 1 ? "" : "s"}`);
        showToast(`Imported: ${parts.join(", ")}`);
      }
    } catch (err) {
      showToast(err.message || "Import failed", true);
    } finally {
      els.catalogImportBtn.disabled = false;
      els.catalogImportInput.value = "";
    }
  });

  // Tab 3: Bulk add
  els.bulkInput.addEventListener("input", scheduleBulkPreview);
  els.bulkSubmitBtn.addEventListener("click", submitBulkAdd);

  // Tab 4: Change log
  els.logSearchInput.addEventListener("input", () => {
    state.logSearch = els.logSearchInput.value;
    renderLogTab();
  });
  els.logToggleAllBtn.addEventListener("click", () => {
    const { groups } = getFilteredLogGroups();
    const collapsible = groups.filter((g) => g.entries.length > 1);
    const allExpanded = collapsible.every((g) => state.expandedLogGroups.has(g.key));
    if (allExpanded) {
      for (const g of collapsible) state.expandedLogGroups.delete(g.key);
    } else {
      for (const g of collapsible) state.expandedLogGroups.add(g.key);
    }
    renderLogTab();
  });

  // Item Details Modal
  els.itemModalClose.addEventListener("click", () => saveItemDetails({ closeAfter: true }));
  els.itemModalDoneBtn.addEventListener("click", () => saveItemDetails({ closeAfter: true }));
  els.itemModal.addEventListener("click", (e) => {
    if (e.target === els.itemModal) saveItemDetails({ closeAfter: true });
  });
  els.itemModalName.addEventListener("input", hideTranslationBar);
  els.itemModalName.addEventListener("blur", () => saveItemDetails());
  els.itemTranslateBtn.addEventListener("click", translateActiveItemName);
  els.itemTranslationDismiss.addEventListener("click", hideTranslationBar);
  els.itemTranslationApply.addEventListener("click", async () => {
    if (!state.lastTranslation) return;
    els.itemModalName.value = state.lastTranslation;
    hideTranslationBar();
    await saveItemDetails();
  });
  els.itemModalNotes.addEventListener("blur", () => saveItemDetails());
  els.itemDeletePermanentBtn.addEventListener("click", async () => {
    if (state.activeItemId === null) return;
    const item = getItemById(state.activeItemId);
    if (!item) return;
    const ok = await askConfirm(
      `Delete "${item.name}" permanently?`,
      "This removes the item, its tags, notes, and photos from both the shopping list and All Items.",
      "Delete"
    );
    if (!ok) return;
    try {
      await api(`/api/items/${item.id}`, { method: "DELETE" });
      closeItemModal();
      await refreshState();
      showToast(`Deleted "${item.name}"`);
    } catch (err) {
      showToast(err.message, true);
    }
  });

  // Gmail-style tag chip widget
  els.tagChipBox.addEventListener("click", () => els.tagChipInput.focus());
  els.tagChipInput.addEventListener("focus", updateTagAc);
  els.tagChipInput.addEventListener("blur", () => setTimeout(hideTagAc, 130));
  els.tagChipInput.addEventListener("input", async () => {
    // Handle mobile keyboards and fast typing that inject comma into value
    if (els.tagChipInput.value.includes(",")) {
      const parts = els.tagChipInput.value.split(",");
      const remainder = parts.pop() || "";
      els.tagChipInput.value = remainder.trimStart();
      await commitTagTokens(parts.join(","));
    }
    updateTagAc();
  });
  els.tagChipInput.addEventListener("keydown", async (e) => {
    if (e.key === ",") {
      e.preventDefault();
      const val = els.tagChipInput.value;
      els.tagChipInput.value = "";
      await commitTagTokens(val);
      updateTagAc();
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (state.tagAcIndex >= 0 && state.tagAcMatches[state.tagAcIndex]) {
        const picked = state.tagAcMatches[state.tagAcIndex];
        els.tagChipInput.value = "";
        hideTagAc();
        await commitTagTokens(picked.name);
      } else if (els.tagChipInput.value.trim()) {
        const val = els.tagChipInput.value;
        els.tagChipInput.value = "";
        await commitTagTokens(val);
        updateTagAc();
      }
    } else if (e.key === "ArrowDown" && !els.tagAcDropdown.classList.contains("hidden")) {
      e.preventDefault();
      state.tagAcIndex = Math.min(state.tagAcIndex + 1, state.tagAcMatches.length - 1);
      highlightAc(els.tagAcDropdown, state.tagAcIndex);
    } else if (e.key === "ArrowUp" && !els.tagAcDropdown.classList.contains("hidden")) {
      e.preventDefault();
      state.tagAcIndex = Math.max(state.tagAcIndex - 1, -1);
      highlightAc(els.tagAcDropdown, state.tagAcIndex);
    } else if (e.key === "Backspace" && !els.tagChipInput.value && state.modalTags.length > 0) {
      state.modalTags.pop();
      renderModalTagChips();
      await persistModalTags();
    } else if (e.key === "Escape") {
      if (!els.tagAcDropdown.classList.contains("hidden")) {
        e.stopPropagation();
        hideTagAc();
      }
    }
  });
  els.tagChipInput.addEventListener("paste", async (e) => {
    const text = (e.clipboardData || window.clipboardData)?.getData("text") || "";
    if (text.includes(",")) {
      e.preventDefault();
      await commitTagTokens(text);
      els.tagChipInput.value = "";
      updateTagAc();
    }
  });

  // Images upload, clipboard & drag-drop
  els.pasteImageBtn.addEventListener("click", uploadFromClipboard);
  els.imageFileInput.addEventListener("change", () => uploadImages(els.imageFileInput.files));
  document.addEventListener("paste", async (e) => {
    if (state.activeItemId === null) return;
    const items = Array.from(e.clipboardData?.items || []);
    const files = [];
    for (const item of items) {
      if (item.type && item.type.startsWith("image/")) {
        const file = item.getAsFile();
        if (file) files.push(file);
      }
    }
    if (files.length === 0) return;
    e.preventDefault();
    const ok = await uploadImages(files);
    if (ok) {
      showToast(
        files.length === 1
          ? "Uploaded image from clipboard"
          : `Uploaded ${files.length} images from clipboard`
      );
    }
  });
  ["dragenter", "dragover"].forEach((evtName) => {
    els.imageDropzone.addEventListener(evtName, (e) => {
      e.preventDefault();
      els.imageDropzone.classList.add("drag-over");
    });
  });
  ["dragleave", "drop"].forEach((evtName) => {
    els.imageDropzone.addEventListener(evtName, (e) => {
      e.preventDefault();
      els.imageDropzone.classList.remove("drag-over");
    });
  });
  els.imageDropzone.addEventListener("drop", (e) => {
    const files = e.dataTransfer?.files;
    if (files && files.length) uploadImages(files);
  });

  // Settings Modal
  els.settingsBtn.addEventListener("click", openSettingsModal);
  els.settingsModalClose.addEventListener("click", closeSettingsModal);
  els.settingsCancelBtn.addEventListener("click", closeSettingsModal);
  els.settingsModal.addEventListener("click", (e) => {
    if (e.target === els.settingsModal) closeSettingsModal();
  });
  els.settingsTabConfig.addEventListener("click", () => switchSettingsTab("config"));
  els.settingsTabLanguages.addEventListener("click", () => switchSettingsTab("languages"));
  els.settingsSaveConfigBtn.addEventListener("click", saveSettingsConfig);

  // Settings Config: Contacts to follow chips
  els.cfgSendersBox.addEventListener("click", () => els.cfgSendersInput.focus());
  els.cfgSendersInput.addEventListener("input", () => {
    if (els.cfgSendersInput.value.includes(",")) {
      const parts = els.cfgSendersInput.value.split(",");
      const remainder = parts.pop() || "";
      els.cfgSendersInput.value = remainder.trimStart();
      commitSenderTokens(parts.join(","));
    }
  });
  els.cfgSendersInput.addEventListener("keydown", (e) => {
    if (e.key === ",") {
      e.preventDefault();
      commitSenderTokens(els.cfgSendersInput.value);
      els.cfgSendersInput.value = "";
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (els.cfgSendersInput.value.trim()) {
        commitSenderTokens(els.cfgSendersInput.value);
        els.cfgSendersInput.value = "";
      }
    } else if (
      e.key === "Backspace" &&
      !els.cfgSendersInput.value &&
      state.settingsSenders.length > 0
    ) {
      state.settingsSenders.pop();
      renderSenderChips();
    }
  });
  els.cfgSendersInput.addEventListener("paste", (e) => {
    const text = (e.clipboardData || window.clipboardData)?.getData("text") || "";
    if (text.includes(",")) {
      e.preventDefault();
      commitSenderTokens(text);
      els.cfgSendersInput.value = "";
    }
  });

  // Settings Config: Secret Clear / Undo buttons
  els.cfgWahaApiKeyClear.addEventListener("click", () => {
    state.settingsClearSecrets.waha_api_key = !state.settingsClearSecrets.waha_api_key;
    applySecretStatus(
      els.cfgWahaApiKeyStatus,
      els.cfgWahaApiKeyClear,
      state.settingsConfig?.waha?.api_key_status,
      state.settingsClearSecrets.waha_api_key
    );
  });
  els.cfgGeminiFreeKeyClear.addEventListener("click", () => {
    state.settingsClearSecrets.gemini_free_key = !state.settingsClearSecrets.gemini_free_key;
    applySecretStatus(
      els.cfgGeminiFreeKeyStatus,
      els.cfgGeminiFreeKeyClear,
      state.settingsConfig?.gemini?.free_api_key_status,
      state.settingsClearSecrets.gemini_free_key
    );
  });
  els.cfgGeminiPaidKeyClear.addEventListener("click", () => {
    state.settingsClearSecrets.gemini_paid_key = !state.settingsClearSecrets.gemini_paid_key;
    applySecretStatus(
      els.cfgGeminiPaidKeyStatus,
      els.cfgGeminiPaidKeyClear,
      state.settingsConfig?.gemini?.paid_api_key_status,
      state.settingsClearSecrets.gemini_paid_key
    );
  });

  // Settings Languages: Add translation
  els.langAddBtn.addEventListener("click", () => {
    state.editingLangIndex = -1;
    state.langDraft = { source: "", target: "" };
    renderLanguageRules();
  });

  // Confirm modal
  els.confirmCancelBtn.addEventListener("click", () => closeConfirm(false));
  els.confirmOkBtn.addEventListener("click", () => closeConfirm(true));
  els.confirmModal.addEventListener("click", (e) => {
    if (e.target === els.confirmModal) closeConfirm(false);
  });

  // Lightbox
  els.lightboxClose.addEventListener("click", closeLightbox);
  els.lightboxPrev.addEventListener("click", () => stepLightbox(-1));
  els.lightboxNext.addEventListener("click", () => stepLightbox(1));
  els.lightbox.addEventListener("click", (e) => {
    if (e.target === els.lightbox) closeLightbox();
  });

  // Global keyboard shortcuts
  document.addEventListener("keydown", (e) => {
    if (!els.lightbox.classList.contains("hidden")) {
      if (e.key === "Escape") closeLightbox();
      else if (e.key === "ArrowLeft") stepLightbox(-1);
      else if (e.key === "ArrowRight") stepLightbox(1);
      return;
    }
    if (!els.confirmModal.classList.contains("hidden")) {
      if (e.key === "Escape") closeConfirm(false);
      return;
    }
    if (!els.settingsModal.classList.contains("hidden") && e.key === "Escape") {
      if (state.editingLangIndex !== -1) {
        state.editingLangIndex = -1;
        renderLanguageRules();
      } else {
        closeSettingsModal();
      }
      return;
    }
    if (!els.itemModal.classList.contains("hidden") && e.key === "Escape") {
      saveItemDetails({ closeAfter: true });
    }
  });

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") refreshState();
  });
}

// Bootstrap
initEls();
initTheme();
bindEvents();
refreshState();
connectWebSocket();
