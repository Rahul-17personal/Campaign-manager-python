async function jsonFetch(url, options={}){const response=await fetch(url,{headers:{"Content-Type":"application/json",...(options.headers||{})},...options});const raw=await response.text();let data={};try{data=raw?JSON.parse(raw):{};}catch{data={detail:raw||response.statusText||"The server returned an unreadable response."};}if(!response.ok){const detail=data.detail??data.message??data.error??("Request failed ("+response.status+").");throw new Error(typeof detail==="string"?detail:JSON.stringify(detail));}return data;}
const byId=id=>document.getElementById(id), selectedAccountIds=new Set(), selectedContactIds=new Set(), existingCampaignContactIds=new Set(window.EXISTING_CAMPAIGN_CONTACT_IDS || []);
let accountCursor=null,contactCursor=null,accountTotal=0,contactTotal=0,audienceContactTotal=null,activeCampaignId=null,autoSelectedInitialContacts=false,lookbackDays=90,contactAccountsSignature=null,contactSearchCompleted=false;
let contactAutoSelecting=false,contactSelectionTouched=false,contactAutoSelectionRun=0,loadingMoreContacts=false,checkingEligibilityChannel=null,contactSearchGeneration=0;
function setMessage(id,message,error=false){const el=byId(id);if(el){el.textContent=message||"";el.classList.toggle("error",error);}}

const INDUSTRY_GROUPS = ["Consumer/EdTech/Retail", "Industrial & Energy", "BFSI", "HCLS", "Other"];
const INDUSTRY_GROUP_MAP = {
  "Consumer/EdTech/Retail": ["Education","Retail","Apparel","Hospitality","Hospitality/Tourism","Restaurants","Food & Beverage","Food & Beverages","Media","Media & Entertainment","Entertainment","Sports"],
  "Industrial & Energy": ["Manufacturing","Engineering","Construction","Chemicals","Machinery","Automotive","Building Materials","Electrical & Electronic Manufacturing","Electronics","Energy","Oil & Energy","Utilities"],
  "BFSI": ["Banking","Banking & Financial Services","Finance","Insurance"],
  "HCLS": ["Healthcare","Biotechnology"],
};
let multiSelects = {};
let openMultiSelect = null;
let dependentFilterOptions = {countries: [], industries: [], states: [], timeZones: [], hqRegions: []};
let loadedAccountRows = [];
let accountMetricsJobId = null;
let accountMetricsStatus = "idle";
let accountMetricsSummary = null;
let metricsPollGeneration = 0;
let accountListFilters = {
  search: "", states: [], timeZones: [], hqRegions: [],
  minContacts: "", maxContacts: "",
  minEngaged: "", maxEngaged: "",
  minNotEngaged: "", maxNotEngaged: "",
  sortBy: "not-engaged-desc",
};

function createMultiSelect(key, containerId, label, placeholder) {
  const host = byId(containerId);
  if (!host) return;
  const state = {key, label, placeholder, options: [], selected: [], query: "", open: false};
  multiSelects[key] = state;
  host.replaceChildren();

  const field = document.createElement("div");
  field.className = "multi-select-field";
  const labelNode = document.createElement("span");
  labelNode.className = "multi-select-label";
  labelNode.textContent = label;
  const control = document.createElement("div");
  control.className = "multi-select-control";
  const trigger = document.createElement("button");
  trigger.type = "button";
  trigger.className = "multi-select-trigger";
  trigger.setAttribute("aria-expanded", "false");
  const summary = document.createElement("span");
  summary.className = "multi-select-summary";
  const chevron = document.createElement("span");
  chevron.className = "multi-select-chevron";
  chevron.textContent = "⌄";
  trigger.append(summary, chevron);

  const menu = document.createElement("div");
  menu.className = "multi-select-menu";
  menu.hidden = true;
  const search = document.createElement("input");
  search.type = "search";
  search.className = "multi-select-search";
  search.placeholder = "Search " + label.toLowerCase() + "…";
  const selectAll = document.createElement("label");
  selectAll.className = "multi-select-select-all";
  const selectAllBox = document.createElement("input");
  selectAllBox.type = "checkbox";
  const selectAllText = document.createElement("span");
  selectAllText.textContent = "Select all shown";
  const selectAllCount = document.createElement("small");
  selectAll.append(selectAllBox, selectAllText, selectAllCount);
  const optionsList = document.createElement("div");
  optionsList.className = "multi-select-options";
  const clear = document.createElement("button");
  clear.type = "button";
  clear.className = "multi-select-clear";
  clear.textContent = "Clear selection";
  menu.append(search, selectAll, optionsList, clear);
  control.append(trigger, menu);
  const hint = document.createElement("small");
  hint.className = "multi-select-hint";
  field.append(labelNode, control, hint);
  host.appendChild(field);

  function matches() {
    const query = state.query.trim().toLowerCase();
    return state.options.filter(option => !query || option.toLowerCase().includes(query));
  }
  function drawOptions() {
    const filtered = matches();
    const selectedFiltered = filtered.filter(option => state.selected.includes(option)).length;
    selectAllBox.checked = filtered.length > 0 && selectedFiltered === filtered.length;
    selectAllBox.indeterminate = selectedFiltered > 0 && selectedFiltered < filtered.length;
    selectAllBox.disabled = filtered.length === 0;
    selectAllCount.textContent = selectedFiltered + "/" + filtered.length;
    optionsList.replaceChildren();
    if (!filtered.length) {
      const empty = document.createElement("div");
      empty.className = "multi-select-empty";
      empty.textContent = "No matches found";
      optionsList.appendChild(empty);
    } else {
      filtered.forEach(option => {
        const row = document.createElement("label");
        row.className = "multi-select-option";
        const box = document.createElement("input");
        box.type = "checkbox";
        box.checked = state.selected.includes(option);
        const text = document.createElement("span");
        text.textContent = option;
        row.append(box, text);
        box.addEventListener("change", () => {
          state.selected = box.checked
            ? [...state.selected, option]
            : state.selected.filter(value => value !== option);
          updateSummary();
          drawOptions();
          onMultiSelectChanged(key);
        });
        optionsList.appendChild(row);
      });
    }
  }
  function updateSummary() {
    const allSelected = state.options.length > 0 && state.selected.length === state.options.length;
    summary.textContent = allSelected ? placeholder : state.selected.length === 0
      ? placeholder : state.selected.length === 1 ? state.selected[0] : state.selected.length + " selected";
    summary.classList.toggle("selected", state.selected.length > 0 && !allSelected);
    hint.textContent = state.selected.length === 0 || allSelected
      ? "No filter applied"
      : state.selected.length + (state.selected.length === 1 ? " selected" : " selected");
    trigger.setAttribute("aria-expanded", String(state.open));
    menu.hidden = !state.open;
    control.classList.toggle("open", state.open);
    drawOptions();
  }
  trigger.addEventListener("click", () => {
    const shouldOpen = !state.open;
    Object.values(multiSelects).forEach(item => { item.open = false; });
    openMultiSelect = shouldOpen ? key : null;
    state.open = shouldOpen;
    Object.values(multiSelects).forEach(item => {
      if (item.key !== key) item.hostUpdate?.();
    });
    updateSummary();
    if (shouldOpen) setTimeout(() => search.focus(), 0);
  });
  search.addEventListener("input", () => { state.query = search.value; drawOptions(); });
  selectAllBox.addEventListener("change", () => {
    const filtered = matches();
    if (selectAllBox.checked) {
      state.selected = [...new Set([...state.selected, ...filtered])];
    } else {
      const remove = new Set(filtered);
      state.selected = state.selected.filter(option => !remove.has(option));
    }
    updateSummary();
    onMultiSelectChanged(key);
  });
  clear.addEventListener("click", () => {
    state.selected = [];
    search.value = "";
    state.query = "";
    updateSummary();
    onMultiSelectChanged(key);
  });
  state.hostUpdate = updateSummary;
  state.setOptions = values => {
    state.options = [...new Set((values || []).filter(value => typeof value === "string" && value.trim()).map(value => value.trim()))].sort((a,b)=>a.localeCompare(b));
    state.selected = state.selected.filter(value => state.options.includes(value));
    updateSummary();
  };
  state.setSelected = values => {
    state.selected = [...new Set((values || []).filter(value => state.options.includes(value)))];
    updateSummary();
  };
  state.clear = () => {state.selected=[];state.query="";search.value="";updateSummary();};
  updateSummary();
}

function selectedValues(key) { return multiSelects[key]?.selected || []; }
function setSelectedValues(key, values) { multiSelects[key]?.setSelected(values); }
function setOptions(key, values) { multiSelects[key]?.setOptions(values); }

function onMultiSelectChanged(key) {
  if (key === "countries") {
    ["states", "timeZones", "hqRegions"].forEach(name => {
      accountListFilters[name] = [];
      multiSelects[name]?.clear();
    });
    loadFilterOptions();
  }
  if (key === "states" || key === "timeZones" || key === "hqRegions") {
    accountListFilters[key] = selectedValues(key);
    applyAccountListFilters();
  }
}

function initDiscoveryMultiSelects() {
  createMultiSelect("countries", "filter-country", "Country", "All countries");
  createMultiSelect("industryGroups", "filter-industry-groups", "Industry groups", "All industry groups");
  createMultiSelect("industries", "filter-industries", "Individual industries", "All industries");
  createMultiSelect("states", "account-state-filter", "State", "All states");
  createMultiSelect("timeZones", "account-time-zone-filter", "Time zone", "All time zones");
  createMultiSelect("hqRegions", "account-hq-region-filter", "Account HQ region", "All HQ regions");
  setOptions("industryGroups", INDUSTRY_GROUPS);
  document.addEventListener("pointerdown", event => {
    if (!openMultiSelect) return;
    const openState = multiSelects[openMultiSelect];
    const targetHost = openState && byId({
      countries:"filter-country", industryGroups:"filter-industry-groups", industries:"filter-industries",
      states:"account-state-filter", timeZones:"account-time-zone-filter", hqRegions:"account-hq-region-filter"
    }[openMultiSelect]);
    if (targetHost && !targetHost.contains(event.target)) {
      openState.open = false;
      openMultiSelect = null;
      openState.hostUpdate?.();
    }
  });
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && openMultiSelect) {
      const state = multiSelects[openMultiSelect];
      state.open = false;
      openMultiSelect = null;
      state.hostUpdate?.();
    }
  });
}

function industryValuesFromGroups() {
  const chosenGroups = selectedValues("industryGroups");
  const grouped = Object.values(INDUSTRY_GROUP_MAP).flat();
  const otherIndustries = dependentFilterOptions.industries.filter(industry => !grouped.includes(industry));
  const mapped = chosenGroups.flatMap(group => group === "Other" ? otherIndustries : (INDUSTRY_GROUP_MAP[group] || []));
  const selected = [...new Set([...mapped, ...selectedValues("industries")])];
  const allAvailable = dependentFilterOptions.industries;
  if (allAvailable.length && allAvailable.every(industry => selected.includes(industry))) return [];
  return selected;
}

function accountFilters() {
  return {
    industry: industryValuesFromGroups().join(","),
    industry_group: "",
    team: byId("team")?.value || "",
    campaign_type: byId("campaign-type")?.value || "",
    country: selectedValues("countries").length === dependentFilterOptions.countries.length ? "" : selectedValues("countries").join(","),
    state: "",
    time_zone: "",
    hq_region: "",
  };
}

function accountSummary() {
  const accountSignature = [...selectedAccountIds].sort().join(",");
  if (contactAccountsSignature !== accountSignature) {
    contactAccountsSignature = accountSignature;
    contactSearchGeneration += 1;
    loadingMoreContacts = false;
    if (byId("load-contacts")) byId("load-contacts").innerHTML = "Next: Review contacts <b>→</b>";
    contactAutoSelectionRun += 1;
    contactAutoSelecting = false;
    contactSelectionTouched = false;
    loadedContacts = [];
    selectedContactIds.clear();
    contactCursor = null;
    contactTotal = 0;
    autoSelectedInitialContacts = false;
    contactSearchCompleted = false;
    eligibilityResults = {EMAIL: null, CALL: null};
    const contactRows = byId("contact-rows");
    if (contactRows) {
      const row = document.createElement("tr");
      const cell = document.createElement("td");
      cell.colSpan = 7;
      cell.className = "empty";
      cell.textContent = selectedAccountIds.size
        ? "Choose Next: Review contacts to load contacts for the selected Accounts."
        : "Select an Account to reveal the contact review stage.";
      row.appendChild(cell);
      contactRows.replaceChildren(row);
    }
    updateSelectionCounts();
  }
  if (byId("account-summary")) byId("account-summary").textContent =
    accountTotal.toLocaleString() + " matching account(s) · " + selectedAccountIds.size + " selected";
  if (byId("selected-account-count")) byId("selected-account-count").textContent = String(selectedAccountIds.size);
  if (byId("load-contacts")) byId("load-contacts").disabled = selectedAccountIds.size === 0;
  if (byId("account-selection-note")) byId("account-selection-note").textContent =
    selectedAccountIds.size + " account(s) selected. Selection is retained when you refine the table filters.";
  // Selecting or changing Accounts must never reveal the Contact step.
  // The Contact step is opened only after the user clicks Next: Review contacts.
  if (byId("contact-stage")) byId("contact-stage").hidden = true;
  if (byId("step-contacts")) byId("step-contacts").classList.remove("active");
}

function numericRangePass(value, minText, maxText) {
  if (value === null || value === undefined || !Number.isFinite(Number(value))) return !minText && !maxText;
  const min = minText === "" ? null : Number(minText);
  const max = maxText === "" ? null : Number(maxText);
  if (min !== null && Number.isFinite(min) && Number(value) < min) return false;
  if (max !== null && Number.isFinite(max) && Number(value) > max) return false;
  return true;
}

function currentVisibleAccounts() {
  const term = accountListFilters.search.trim().toLowerCase();
  let rows = loadedAccountRows.filter(row => {
    if (term && ![row.name,row.industry,row.country,row.state,row.time_zone,row.hq_region].some(value => String(value || "").toLowerCase().includes(term))) return false;
    if (accountListFilters.states.length && !accountListFilters.states.includes(row.state)) return false;
    if (accountListFilters.timeZones.length && !accountListFilters.timeZones.includes(row.time_zone)) return false;
    if (accountListFilters.hqRegions.length && !accountListFilters.hqRegions.includes(row.hq_region)) return false;
    if (!numericRangePass(row.contact_count, accountListFilters.minContacts, accountListFilters.maxContacts)) return false;
    if (!numericRangePass(row.engaged_contact_count, accountListFilters.minEngaged, accountListFilters.maxEngaged)) return false;
    if (!numericRangePass(row.not_engaged_contact_count, accountListFilters.minNotEngaged, accountListFilters.maxNotEngaged)) return false;
    return true;
  });
  const sortValue = row => {
    if (accountListFilters.sortBy.startsWith("contacts")) return Number(row.contact_count ?? -1);
    if (accountListFilters.sortBy.startsWith("engaged")) return Number(row.engaged_contact_count ?? -1);
    if (accountListFilters.sortBy.startsWith("not-engaged")) return Number(row.not_engaged_contact_count ?? -1);
    return 0;
  };
  rows = [...rows].sort((a,b) => {
    if (accountListFilters.sortBy === "name") return String(a.name || "").localeCompare(String(b.name || ""));
    const diff = sortValue(a) - sortValue(b);
    return accountListFilters.sortBy.endsWith("-asc") ? diff || String(a.name || "").localeCompare(String(b.name || "")) :
      -diff || String(a.name || "").localeCompare(String(b.name || ""));
  });
  return rows;
}

function renderAccount(row) {
  const tr = document.createElement("tr");
  tr.dataset.accountId = row.id;
  const select = document.createElement("td");
  const check = document.createElement("input");
  check.type = "checkbox";
  check.checked = selectedAccountIds.has(row.id);
  check.setAttribute("aria-label", "Select " + (row.name || "account"));
  check.disabled = selectedAccountIds.size >= 50 && !check.checked;
  check.addEventListener("change", () => {
    if (check.checked && selectedAccountIds.size >= 50) {
      check.checked = false;
      setMessage("discovery-message", "You can select up to 50 Accounts for one contact discovery batch.", true);
      return;
    }
    if (check.checked) selectedAccountIds.add(row.id);
    else selectedAccountIds.delete(row.id);
    accountSummary();
    renderAccountTable();
  });
  select.appendChild(check);
  tr.appendChild(select);
  const accountName = document.createElement("td");
  const name = document.createElement("strong");
  name.className = "account-name";
  name.textContent = row.name || "Unnamed Account";
  accountName.appendChild(name);
  tr.appendChild(accountName);
  const cells = [
    {value: row.industry},
    {value: [row.country,row.state].filter(Boolean).join(", ") || "—"},
    {value: row.time_zone || "—"},
    {value: row.hq_region || "—"},
    {value: row.contact_count},
    {value: row.engaged_contact_count, className: "engaged-count-cell"},
    {value: row.not_engaged_contact_count, className: "not-engaged-count-cell"},
  ];
  for (const item of cells) {
    const cell = document.createElement("td");
    cell.textContent = item.value === null || item.value === undefined ? "—" : String(item.value);
    if (item.className) cell.className = item.className;
    tr.appendChild(cell);
  }
  return tr;
}

function renderAccountTable() {
  const rows = byId("account-rows");
  if (!rows) return;
  const visible = currentVisibleAccounts();
  rows.replaceChildren();
  visible.forEach(account => rows.appendChild(renderAccount(account)));
  if (!visible.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 9;
    cell.className = "empty";
    cell.textContent = loadedAccountRows.length ? "No Accounts match these filters." : "No matching Accounts.";
    row.appendChild(cell);
    rows.appendChild(row);
  }
  const selectAll = byId("select-all-accounts");
  if (selectAll) selectAll.checked = visible.length > 0 && visible.every(account => selectedAccountIds.has(account.id));
  if (byId("account-filter-summary")) byId("account-filter-summary").textContent =
    visible.length + " visible of " + loadedAccountRows.length + " loaded · " + accountTotal.toLocaleString() + " matching Accounts";
  if (byId("account-selection-note")) byId("account-selection-note").textContent =
    selectedAccountIds.size + " selected · Selection is retained when filters change.";
}

function updateAccountRangeControls(enabled) {
  ["min-total-contacts","max-total-contacts","min-engaged-contacts","max-engaged-contacts","min-not-engaged-contacts","max-not-engaged-contacts"].forEach(id => {
    if (byId(id)) byId(id).disabled = !enabled;
  });
  if (byId("account-metrics-status")) {
    byId("account-metrics-status").textContent = enabled
      ? "Full-audience engagement is calculated. Use ranges and sorting to prioritise accounts."
      : "Per-account engagement is being calculated across the full matching Contact audience. Count filters unlock when complete.";
    byId("account-metrics-status").classList.toggle("complete", enabled);
  }
}

function applyAccountListFilters() {
  accountListFilters.search = byId("account-search")?.value || "";
  accountListFilters.minContacts = byId("min-total-contacts")?.value || "";
  accountListFilters.maxContacts = byId("max-total-contacts")?.value || "";
  accountListFilters.minEngaged = byId("min-engaged-contacts")?.value || "";
  accountListFilters.maxEngaged = byId("max-engaged-contacts")?.value || "";
  accountListFilters.minNotEngaged = byId("min-not-engaged-contacts")?.value || "";
  accountListFilters.maxNotEngaged = byId("max-not-engaged-contacts")?.value || "";
  accountListFilters.sortBy = byId("account-sort-by")?.value || "not-engaged-desc";
  accountListFilters.states = selectedValues("states");
  accountListFilters.timeZones = selectedValues("timeZones");
  accountListFilters.hqRegions = selectedValues("hqRegions");
  renderAccountTable();
}

async function loadFilterOptions() {
  if (!multiSelects.countries) return;
  try {
    const params = new URLSearchParams();
    selectedValues("countries").forEach(country => params.append("country", country));
    const result = await jsonFetch("/api/accounts/filter-options" + (params.toString() ? "?" + params.toString() : ""));
    dependentFilterOptions = {
      countries: result.countries || [],
      industries: result.industries || [],
      states: result.states || [],
      timeZones: result.time_zones || [],
      hqRegions: result.hq_regions || [],
    };
    setOptions("countries", dependentFilterOptions.countries);
    setOptions("industries", dependentFilterOptions.industries);
    setOptions("industryGroups", INDUSTRY_GROUPS);
    setOptions("states", dependentFilterOptions.states);
    setOptions("timeZones", dependentFilterOptions.timeZones);
    setOptions("hqRegions", dependentFilterOptions.hqRegions);
    if (byId("teams-list")) {
      byId("teams-list").replaceChildren(...(result.teams || []).map(value => {
        const option = document.createElement("option"); option.value = value; return option;
      }));
    }
    if (byId("campaign-types-list")) {
      byId("campaign-types-list").replaceChildren(...(result.campaign_types || []).map(value => {
        const option = document.createElement("option"); option.value = value; return option;
      }));
    }
  } catch (error) {
    setMessage("discovery-message", "Filter options unavailable: " + error.message, true);
  }
}

function mergeAccountMetrics(summary) {
  if (!summary) return;
  accountMetricsSummary = summary;
  const byAccount = summary.by_account || {};
  loadedAccountRows = loadedAccountRows.map(row => {
    const metrics = byAccount[row.id];
    return metrics ? {
      ...row,
      contact_count: metrics.total_contacts,
      engaged_contact_count: metrics.engaged_contacts,
      not_engaged_contact_count: metrics.not_engaged_contacts,
    } : {...row, engaged_contact_count: 0, not_engaged_contact_count: row.contact_count || 0};
  });
  updateAudienceMetricsFromSummary(summary);
  updateAccountRangeControls(true);
  renderAccountTable();
}

function updateAudienceMetricsFromSummary(summary) {
  if (byId("audience-contacts")) byId("audience-contacts").textContent = Number(summary.total_contacts || 0).toLocaleString();
  if (byId("audience-engaged")) byId("audience-engaged").textContent = Number(summary.engaged || 0).toLocaleString();
  if (byId("audience-not-engaged")) byId("audience-not-engaged").textContent = Number(summary.not_engaged || 0).toLocaleString();
  if (byId("audience-email-activity")) byId("audience-email-activity").textContent = Number(summary.email_engaged || 0).toLocaleString();
  if (byId("audience-call-activity")) byId("audience-call-activity").textContent = Number(summary.call_engaged || 0).toLocaleString();
  if (byId("audience-other-activity")) byId("audience-other-activity").textContent = Number(summary.task_engaged || 0).toLocaleString();
}

async function pollAccountMetrics(jobId, generation) {
  try {
    const result = await jsonFetch("/api/accounts/metrics?job_id=" + encodeURIComponent(jobId));
    if (generation !== metricsPollGeneration) return;
    accountMetricsStatus = result.status;
    const percent = result.total_contacts ? Math.min(100, Math.round(result.processed_contacts * 100 / result.total_contacts)) : 100;
    if (byId("account-metrics-status") && result.status !== "completed" && result.status !== "failed") {
      byId("account-metrics-status").textContent = "Calculating Contact engagement… " + percent + "% (" + Number(result.processed_contacts || 0).toLocaleString() + " / " + Number(result.total_contacts || 0).toLocaleString() + ")";
    }
    if (result.status === "completed") {
      mergeAccountMetrics(result.summary);
      setMessage("discovery-message", "Account engagement calculation completed. Refine the account list using Min/Max ranges and engagement sorting.");
      return;
    }
    if (result.status === "failed") {
      updateAccountRangeControls(false);
      setAudienceMetricsUnavailable();
      if (byId("account-metrics-status")) byId("account-metrics-status").textContent = "Engagement calculation failed: " + (result.error || "Unknown Salesforce error");
      return;
    }
    setTimeout(() => pollAccountMetrics(jobId, generation), 1600);
  } catch (error) {
    if (generation !== metricsPollGeneration) return;
    if (/not found or has expired/i.test(error.message)) {
      setAudienceMetricsUnavailable();
      if (byId("account-metrics-status")) byId("account-metrics-status").textContent =
        "Engagement calculation is no longer available. Run Find accounts again to restart it.";
      return;
    }
    if (byId("account-metrics-status")) byId("account-metrics-status").textContent = "Could not refresh engagement progress: " + error.message;
    setTimeout(() => pollAccountMetrics(jobId, generation), 3000);
  }
}

async function loadAccounts(next = false) {
  const button = byId("search-accounts"), rows = byId("account-rows");
  if (!rows) return;
  if (!next) {
    rows.replaceChildren();
    selectedAccountIds.clear();
    contactAccountsSignature = null;
    contactSearchCompleted = false;
    if (byId("contact-stage")) byId("contact-stage").hidden = true;
    if (byId("audience-metrics")) byId("audience-metrics").hidden = true;
    if (byId("account-selection-panel")) byId("account-selection-panel").hidden = true;
    accountCursor = null;
    accountTotal = 0;
    audienceContactTotal = null;
    loadedAccountRows = [];
    accountMetricsJobId = null;
    accountMetricsStatus = "idle";
    accountMetricsSummary = null;
    metricsPollGeneration += 1;
    updateAccountRangeControls(false);
    updateAudienceMetrics();
  }
  button.disabled = true;
  button.textContent = next ? "Loading…" : "Searching…";
  setMessage("discovery-message", "");
  try {
    const values = next
      ? {...accountFilters(), next_records_url: accountCursor || "", metrics_job_id: accountMetricsJobId || "", sort_by: "name", sort_order: "ASC", lookback_days: String(Number(byId("lookback-days")?.value || 90))}
      : {...accountFilters(), sort_by: "name", sort_order: "ASC", lookback_days: String(Number(byId("lookback-days")?.value || 90))};
    const params = new URLSearchParams(values);
    const data = await jsonFetch("/api/accounts/overview?" + params.toString());
    if (!next) {
      if (byId("audience-metrics")) byId("audience-metrics").hidden = false;
      if (byId("account-selection-panel")) byId("account-selection-panel").hidden = false;
      accountTotal = data.total_size || 0;
      audienceContactTotal = Number(data.metrics_total ?? 0);
      accountMetricsJobId = data.metrics_job_id || null;
      accountMetricsStatus = data.metrics_status || "running";
      if (byId("audience-accounts")) byId("audience-accounts").textContent = accountTotal.toLocaleString();
      if (data.metrics_status === "failed") {
        setAudienceMetricsUnavailable();
        if (byId("account-metrics-status")) byId("account-metrics-status").textContent =
          "Engagement calculation failed: " + (data.metrics_error || "Unknown Salesforce error");
      } else if (data.metrics_status !== "completed") {
        setAudienceMetricsPending(audienceContactTotal);
      }
      if (accountMetricsJobId && data.metrics_status !== "completed" && data.metrics_status !== "failed") {
        metricsPollGeneration += 1;
        pollAccountMetrics(accountMetricsJobId, metricsPollGeneration);
      }
    }
    loadedAccountRows.push(...(data.records || []));
    if (accountMetricsStatus === "completed" && accountMetricsSummary) mergeAccountMetrics(accountMetricsSummary);
    else if (data.metrics_status === "completed" && data.metrics_summary) mergeAccountMetrics(data.metrics_summary);
    accountCursor = data.next_records_url || null;
    if (byId("load-more-accounts")) byId("load-more-accounts").hidden = !accountCursor;
    accountSummary();
    renderAccountTable();
    await loadFilterOptions();
    updateAudienceMetrics();
  } catch (error) {
    setMessage("discovery-message", error.message, true);
  } finally {
    button.disabled = false;
    button.textContent = "Find accounts";
  }
}
byId("search-accounts")?.addEventListener("click", () => loadAccounts(false));
byId("load-more-accounts")?.addEventListener("click", () => loadAccounts(true));
byId("account-search")?.addEventListener("input", applyAccountListFilters);
byId("account-sort-by")?.addEventListener("change", applyAccountListFilters);
["min-total-contacts","max-total-contacts","min-engaged-contacts","max-engaged-contacts","min-not-engaged-contacts","max-not-engaged-contacts"].forEach(id => {
  byId(id)?.addEventListener("input", applyAccountListFilters);
});
byId("clear-account-filters")?.addEventListener("click", () => {
  accountListFilters = {...accountListFilters, search:"",states:[],timeZones:[],hqRegions:[],minContacts:"",maxContacts:"",minEngaged:"",maxEngaged:"",minNotEngaged:"",maxNotEngaged:"",sortBy:"not-engaged-desc"};
  if (byId("account-search")) byId("account-search").value = "";
  ["min-total-contacts","max-total-contacts","min-engaged-contacts","max-engaged-contacts","min-not-engaged-contacts","max-not-engaged-contacts"].forEach(id => { if(byId(id)) byId(id).value = ""; });
  ["states","timeZones","hqRegions"].forEach(key => multiSelects[key]?.clear());
  if (byId("account-sort-by")) byId("account-sort-by").value = "not-engaged-desc";
  renderAccountTable();
});
byId("reset-discovery-filters")?.addEventListener("click", () => {
  ["team","campaign-type"].forEach(id => { if(byId(id)) byId(id).value = ""; });
  ["countries","industryGroups","industries","states","timeZones","hqRegions"].forEach(key => multiSelects[key]?.clear());
  accountListFilters = {search:"",states:[],timeZones:[],hqRegions:[],minContacts:"",maxContacts:"",minEngaged:"",maxEngaged:"",minNotEngaged:"",maxNotEngaged:"",sortBy:"not-engaged-desc"};
  if (byId("lookback-days")) byId("lookback-days").value = "90";
  loadFilterOptions();
});
byId("select-all-accounts")?.addEventListener("change", event => {
  const visible = currentVisibleAccounts();
  const checked = event.target.checked;
  if (checked && new Set([...selectedAccountIds, ...visible.map(item => item.id)]).size > 50) {
    event.target.checked = false;
    setMessage("discovery-message", "You can select up to 50 Accounts. Refine the filter or select fewer Accounts.", true);
    return;
  }
  visible.forEach(account => {
    const checkbox = document.querySelector('#account-rows tr[data-account-id="' + account.id + '"] input[type=checkbox]');
    if (checkbox) checkbox.checked = checked;
    if (checked) selectedAccountIds.add(account.id);
    else selectedAccountIds.delete(account.id);
  });
  accountSummary();
  renderAccountTable();
});

byId("prompt-example")?.addEventListener("click",()=>{if(byId("campaign-prompt"))byId("campaign-prompt").value="Technology companies in the US and UK, with no recent engagement in the last 90 days.";});
byId("reset-discovery-filters")?.addEventListener("click",()=>{["team","campaign-type","country","industry-group","industry","state","time-zone","hq-region"].forEach(id=>{if(byId(id))byId(id).value="";});if(byId("lookback-days"))byId("lookback-days").value="90";loadFilterOptions();});
byId("select-all-accounts")?.addEventListener("change",event=>{const checked=event.target.checked;document.querySelectorAll("#account-rows tr[data-account-id]:not([hidden])").forEach(row=>{const box=row.querySelector('input[type="checkbox"]');if(box)box.checked=checked;if(checked)selectedAccountIds.add(row.dataset.accountId);else selectedAccountIds.delete(row.dataset.accountId);});accountSummary();});
byId("parse-campaign-prompt")?.addEventListener("click",async()=>{
 const button=byId("parse-campaign-prompt"),prompt=byId("campaign-prompt")?.value.trim();
 if(!prompt)return setMessage("ai-prompt-message","Describe the audience first.",true);
 button.disabled=true;button.textContent="Generating…";
 try{
  const f=await jsonFetch("/api/campaigns/parse",{method:"POST",body:JSON.stringify({prompt})});
  if(byId("team"))byId("team").value=f.team||"";
  if(byId("campaign-type"))byId("campaign-type").value=f.campaignType||"";
  lookbackDays=Number(f.lookbackDays||90);
  if(byId("lookback-days"))byId("lookback-days").value=lookbackDays;
  await loadFilterOptions();
  setSelectedValues("countries",f.countries||[]);
  setSelectedValues("industryGroups",f.industryGroups||[]);
  setSelectedValues("industries",f.industries||[]);
  await loadFilterOptions();
  setSelectedValues("states",f.states||[]);
  setSelectedValues("timeZones",f.timeZones||[]);
  setSelectedValues("hqRegions",f.hqRegions||[]);
  setMessage("ai-prompt-message","Filters generated. Review the selected values, then search Salesforce accounts.");
 }catch(error){setMessage("ai-prompt-message",error.message,true);}
 finally{button.disabled=false;button.textContent="✧ Suggest filters";}
});

let loadedContacts = [];
let contactFilter = "all";
let eligibilityResults = {EMAIL: null, CALL: null};
let campaignMetadata = null;

function currentChannel() {
  return window.EXISTING_CAMPAIGN_CHANNEL || byId("campaign-channel")?.value || "EMAIL";
}

function selectedContactList() {
  return [...selectedContactIds];
}

function contactIsEmailEligible(contact) {
  // Match the original Next.js contact-table tab: this view reflects the
  // Salesforce email opt-out flag. Full eligibility is rechecked separately
  // before a campaign is saved.
  return contact.email_opt_out === false;
}

function contactIsCallEligible(contact) {
  return Boolean(String(contact.mobile_phone || "").trim())
    && contact.do_not_call === false
    && !contact.engaged;
}

function setAudienceMetricsPending(totalContacts) {
  if (totalContacts !== null && totalContacts !== undefined && Number.isFinite(Number(totalContacts))) {
    audienceContactTotal = Number(totalContacts);
  }
  if (byId("audience-contacts") && audienceContactTotal !== null) {
    byId("audience-contacts").textContent = audienceContactTotal.toLocaleString();
  }
  ["audience-engaged","audience-not-engaged","audience-email-activity","audience-call-activity","audience-other-activity"]
    .forEach(id => { if (byId(id)) byId(id).textContent = "Calculating…"; });
}

function setAudienceMetricsUnavailable() {
  ["audience-engaged","audience-not-engaged","audience-email-activity","audience-call-activity","audience-other-activity"]
    .forEach(id => { if (byId(id)) byId(id).textContent = "Unavailable"; });
}

function updateAudienceMetrics() {
  if (byId("audience-accounts")) byId("audience-accounts").textContent = accountTotal ? accountTotal.toLocaleString() : (loadedAccountRows.length ? loadedAccountRows.length.toLocaleString() : "—");
  if (accountMetricsSummary) {
    updateAudienceMetricsFromSummary(accountMetricsSummary);
    return;
  }
  if (byId("audience-contacts")) {
    const total = audienceContactTotal !== null ? audienceContactTotal : (contactTotal || loadedContacts.length);
    byId("audience-contacts").textContent = audienceContactTotal !== null || total ? Number(total).toLocaleString() : "—";
  }
  // Once an account search has started, these cards represent the full audience.
  // Do not replace their pending state with counts from only the selected contact page.
  if (audienceContactTotal !== null || !loadedContacts.length) return;
  const engaged = loadedContacts.filter((item) => item.engaged).length;
  if (byId("audience-engaged")) byId("audience-engaged").textContent = engaged.toLocaleString();
  if (byId("audience-not-engaged")) byId("audience-not-engaged").textContent = (loadedContacts.length - engaged).toLocaleString();
  if (byId("audience-email-activity")) byId("audience-email-activity").textContent = loadedContacts.filter((item) => item.email_engaged).length.toLocaleString();
  if (byId("audience-call-activity")) byId("audience-call-activity").textContent = loadedContacts.filter((item) => item.call_engaged).length.toLocaleString();
  if (byId("audience-other-activity")) byId("audience-other-activity").textContent = loadedContacts.filter((item) => item.task_engaged).length.toLocaleString();
}

function updateSelectionCounts() {
  const count = selectedContactIds.size;
  const total = contactTotal || loadedContacts.length;
  if (byId("contact-count")) byId("contact-count").textContent =
    contactSearchCompleted ? total.toLocaleString() + " contacts" : (selectedAccountIds.size ? "Ready to load" : "0 contacts");
  if (byId("selected-count")) byId("selected-count").textContent = count + " selected";
  const additionCapacity = window.EXISTING_CAMPAIGN_ID ? Math.max(0, Number(window.EXISTING_CAMPAIGN_MAX_CONTACTS || 50) - existingCampaignContactIds.size) : 50;
  if (byId("contact-selection-summary")) byId("contact-selection-summary").textContent = count + " selected · " + (window.EXISTING_CAMPAIGN_ID ? additionCapacity + " slots available · 50 contacts maximum per campaign" : "50 contacts maximum per campaign");
  if (byId("batch-count")) byId("batch-count").textContent = count + " / 50";
  if (byId("contact-results-summary")) byId("contact-results-summary").textContent =
    contactSearchCompleted
      ? loadedContacts.length.toLocaleString() + " loaded of " + total.toLocaleString() + " matching contacts"
      : (selectedAccountIds.size ? "Choose Next: Review contacts to load the selected Accounts." : "Select an Account to load matching contacts.");
  if (byId("contact-activity-window")) byId("contact-activity-window").textContent = (Number(byId("lookback-days")?.value || 90)) + " days";
  if (byId("eligibility-lookback")) byId("eligibility-lookback").textContent = String(Number(byId("lookback-days")?.value || 90));
  if (byId("add-selected-contacts")) {
    const eligibility = eligibilityResults[currentChannel()];
    byId("add-selected-contacts").disabled = !window.EXISTING_CAMPAIGN_ID || count === 0 || count > Math.max(0, Number(window.EXISTING_CAMPAIGN_MAX_CONTACTS || 50) - existingCampaignContactIds.size)
      || !eligibility || eligibility.channel !== currentChannel() || eligibility.eligible_count !== count;
  }
  if (byId("create-campaign")) {
    const fields = campaignMetadata?.fields || {};
    const metaReady = Boolean(campaignMetadata?.object_createable)
      && (!fields.Type?.available || Boolean(byId("sf-campaign-type")?.value))
      && (!fields.Status?.available || Boolean(byId("sf-campaign-status")?.value));
    const eligibility = eligibilityResults[currentChannel()];
    const eligibilityReady = Boolean(eligibility && eligibility.eligible_count === count && eligibility.channel === currentChannel());
    byId("create-campaign").disabled = count === 0 || count > 50
      || !byId("campaign-name")?.value.trim() || !metaReady || !eligibilityReady;
  }
  if (byId("load-contacts")) byId("load-contacts").disabled = selectedAccountIds.size === 0;
  if (byId("load-more-contacts")) byId("load-more-contacts").disabled = contactAutoSelecting || loadingMoreContacts;
  if (byId("check-email-eligibility")) byId("check-email-eligibility").disabled = count === 0 || contactAutoSelecting || checkingEligibilityChannel !== null;
  if (byId("check-call-eligibility")) byId("check-call-eligibility").disabled = count === 0 || contactAutoSelecting || checkingEligibilityChannel !== null;
  document.querySelectorAll("#contact-rows input[type=checkbox]").forEach((box) => {
    const contactId = box.closest("tr")?.dataset.contactId;
    const alreadyInCampaign = Boolean(contactId && existingCampaignContactIds.has(contactId));
    const selectionLimit = window.EXISTING_CAMPAIGN_ID ? Math.max(0, Number(window.EXISTING_CAMPAIGN_MAX_CONTACTS || 50) - existingCampaignContactIds.size) : 50;
    if (!box.checked) box.disabled = alreadyInCampaign || count >= selectionLimit;
  });
  const email = eligibilityResults.EMAIL;
  const call = eligibilityResults.CALL;
  if (byId("email-eligible-count")) byId("email-eligible-count").textContent = email ? String(email.eligible_count) : "—";
  if (byId("call-eligible-count")) byId("call-eligible-count").textContent = call ? String(call.eligible_count) : "—";
  if (byId("email-eligible-caption")) byId("email-eligible-caption").textContent = email ? (email.excluded_count + " excluded") : "Run the email eligibility check below.";
  if (byId("call-eligible-caption")) byId("call-eligible-caption").textContent = call ? (call.excluded_count + " excluded") : "Run the calling eligibility check below.";
  if (byId("contact-eligibility-summary")) byId("contact-eligibility-summary").textContent =
    "Email excluded: " + (email ? email.excluded_count : "not checked") + " · Calling excluded: " + (call ? call.excluded_count : "not checked");
}

function contactMatchesFilter(contact) {
  const query = (byId("contact-search")?.value || "").trim().toLowerCase();
  if (query && ![contact.name, contact.email, contact.phone, contact.mobile_phone, contact.title].some((value) => String(value || "").toLowerCase().includes(query))) return false;
  if (contactFilter === "not-engaged") return !contact.engaged;
  if (contactFilter === "email") return Boolean(contact.email_engaged);
  if (contactFilter === "call") return Boolean(contact.call_engaged);
  if (contactFilter === "tasks") return Boolean(contact.task_engaged);
  if (contactFilter === "email-eligible") return contactIsEmailEligible(contact);
  if (contactFilter === "call-eligible") return contactIsCallEligible(contact);
  return true;
}

function renderContact(contact) {
  const tr = document.createElement("tr");
  tr.dataset.engaged = String(Boolean(contact.engaged));
  tr.dataset.contactId = contact.id;
  tr.dataset.emailOptOut = String(contact.email_opt_out);
  tr.dataset.dnc = String(contact.do_not_call);
  tr.dataset.emailEngaged = String(Boolean(contact.email_engaged));
  tr.dataset.callEngaged = String(Boolean(contact.call_engaged));
  tr.dataset.taskEngaged = String(Boolean(contact.task_engaged));

  const selectCell = document.createElement("td");
  const box = document.createElement("input");
  box.type = "checkbox";
  const alreadyInCampaign = existingCampaignContactIds.has(contact.id);
  box.checked = selectedContactIds.has(contact.id);
  const selectionLimit = window.EXISTING_CAMPAIGN_ID ? Math.max(0, Number(window.EXISTING_CAMPAIGN_MAX_CONTACTS || 50) - existingCampaignContactIds.size) : 50;
  box.disabled = alreadyInCampaign || (selectedContactIds.size >= selectionLimit && !box.checked);
  box.setAttribute("aria-label", "Select " + (contact.name || "contact"));
  box.addEventListener("change", () => {
    contactSelectionTouched = true;
    contactAutoSelectionRun += 1;
    contactAutoSelecting = false;
    autoSelectedInitialContacts = true;
    if (box.checked) selectedContactIds.add(contact.id);
    else selectedContactIds.delete(contact.id);
    eligibilityResults = {EMAIL: null, CALL: null};
    updateSelectionCounts();
    setMessage("campaign-message", "Manual selection updated. Automatic default selection will not overwrite your changes.");
  });
  selectCell.appendChild(box);
  tr.appendChild(selectCell);

  const contactCell = document.createElement("td");
  const name = document.createElement("strong");
  name.textContent = contact.name || "Unnamed contact";
  const title = document.createElement("small");
  title.className = "contact-secondary";
  title.textContent = alreadyInCampaign ? "Already in this campaign" : (contact.title || "Salesforce Contact");
  contactCell.append(name, title);
  tr.appendChild(contactCell);

  for (const value of [contact.account_name, contact.email, contact.mobile_phone]) {
    const td = document.createElement("td");
    td.textContent = value || "—";
    tr.appendChild(td);
  }

  const activityCell = document.createElement("td");
  const activityTags = [];
  if (contact.email_engaged) activityTags.push("Email");
  if (contact.call_engaged) activityTags.push("Call");
  if (contact.task_engaged) activityTags.push("Task");
  activityCell.textContent = activityTags.length ? activityTags.join(" · ") : "No recent activity";
  activityCell.className = contact.engaged ? "contact-activity engaged" : "contact-activity clear";
  tr.appendChild(activityCell);

  const eligibilityCell = document.createElement("td");
  const emailFlag = contact.email_opt_out === false ? "Email ✓" : contact.email_opt_out === true ? "Email opt-out" : "Email unknown";
  const callFlag = contact.do_not_call === false && contact.mobile_phone ? "Call ✓" : contact.do_not_call === true ? "Do Not Call" : "Call unavailable";
  eligibilityCell.textContent = emailFlag + " · " + callFlag;
  tr.appendChild(eligibilityCell);
  return tr;
}

function renderContactRows() {
  const rows = byId("contact-rows");
  if (!rows) return;
  rows.replaceChildren();
  const visible = loadedContacts.filter(contactMatchesFilter);
  for (const contact of visible) rows.appendChild(renderContact(contact));
  if (!visible.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 7;
    cell.className = "empty";
    cell.textContent = loadedContacts.length ? "No contacts match this tab or search." : "No contacts were returned for the selected Accounts.";
    row.appendChild(cell);
    rows.appendChild(row);
  }
  if (byId("select-all-contacts")) byId("select-all-contacts").checked = visible.length > 0 && visible.every((item) => selectedContactIds.has(item.id));
}

function setContactFilter(filter) {
  contactFilter = filter;
  document.querySelectorAll("[data-contact-filter]").forEach((button) => button.classList.toggle("active", button.dataset.contactFilter === filter));
  renderContactRows();
  updateSelectionCounts();
}

async function loadContacts(next = false) {
  const stage = byId("contact-stage");
  const rows = byId("contact-rows");
  if (!stage || !rows) return;
  if (next && (contactAutoSelecting || loadingMoreContacts)) return;
  const requestGeneration = next ? contactSearchGeneration : ++contactSearchGeneration;
  if (!selectedAccountIds.size) {
    setMessage("contact-load-message", "Select at least one Account before reviewing Contacts.", true);
    return;
  }
  setMessage("contact-load-message", "");
  if (next) {
    loadingMoreContacts = true;
    updateSelectionCounts();
  }
  const nextButton = byId("load-contacts");
  if (!next && nextButton) {
    nextButton.disabled = true;
    nextButton.textContent = "Loading contacts…";
  }
  if (!next) {
    contactAutoSelectionRun += 1;
    contactAutoSelecting = false;
    contactSelectionTouched = false;
    // Keep the Contact step hidden until Salesforce successfully returns its rows.
    stage.hidden = true;
    rows.replaceChildren();
    loadedContacts = [];
    selectedContactIds.clear();
    contactCursor = null;
    contactTotal = 0;
    autoSelectedInitialContacts = false;
    contactSearchCompleted = false;
    eligibilityResults = {EMAIL: null, CALL: null};
    setContactFilter("all");
  }
  const params = new URLSearchParams();
  params.set("lookback_days", String(Number(byId("lookback-days")?.value || 90)));
  params.set("limit", "100");
  if (next) params.set("next_records_url", contactCursor || "");
  else params.set("account_ids", [...selectedAccountIds].join(","));
  try {
    const data = await jsonFetch("/api/contacts/search?" + params);
    if (requestGeneration !== contactSearchGeneration) return;
    if (!next) contactTotal = data.total_size || 0;
    const pageContacts = data.records || [];
    const byIdMap = new Map(loadedContacts.map((item) => [item.id, item]));
    for (const item of pageContacts) byIdMap.set(item.id, item);
    loadedContacts = [...byIdMap.values()];
    if (!next) {
      selectedContactIds.clear();
      loadedContacts.filter((contact) => !contact.engaged && !existingCampaignContactIds.has(contact.id)).slice(0, window.EXISTING_CAMPAIGN_ID ? Math.min(10, Math.max(0, Number(window.EXISTING_CAMPAIGN_MAX_CONTACTS || 50) - existingCampaignContactIds.size)) : 10)
        .forEach((contact) => selectedContactIds.add(contact.id));
    }
    contactCursor = data.next_records_url || null;
    contactSearchCompleted = true;
    if (byId("load-more-contacts")) byId("load-more-contacts").hidden = !contactCursor;
    renderContactRows();
    updateSelectionCounts();
    updateAudienceMetrics();
    if (byId("step-contacts")) byId("step-contacts").classList.add("active");
    stage.hidden = false;
    setMessage("discovery-message", "");
    if (!next) {
      stage.scrollIntoView({behavior: "smooth", block: "start"});
      void completeAutomaticContactSelection();
    }
  } catch (error) {
    if (requestGeneration === contactSearchGeneration) {
      setMessage("contact-load-message", error.message || "Unable to load Contacts from Salesforce.", true);
    }
  } finally {
    if (next && requestGeneration === contactSearchGeneration) {
      loadingMoreContacts = false;
      updateSelectionCounts();
    }
    if (!next && requestGeneration === contactSearchGeneration && nextButton) {
      nextButton.disabled = selectedAccountIds.size === 0;
      nextButton.innerHTML = "Next: Review contacts <b>→</b>";
    }
  }
}

async function completeAutomaticContactSelection() {
  const runId = ++contactAutoSelectionRun;
  const getDefaultIds = () => loadedContacts
    .filter(contact => !contact.engaged && !existingCampaignContactIds.has(contact.id))
    .slice(0, window.EXISTING_CAMPAIGN_ID ? Math.min(10, Math.max(0, Number(window.EXISTING_CAMPAIGN_MAX_CONTACTS || 50) - existingCampaignContactIds.size)) : 10)
    .map(contact => contact.id);
  let defaultIds = getDefaultIds();

  if (!contactSelectionTouched) {
    selectedContactIds.clear();
    defaultIds.forEach(id => selectedContactIds.add(id));
  }

  if (defaultIds.length >= 10 || !contactCursor) {
    autoSelectedInitialContacts = true;
    renderContactRows();
    updateSelectionCounts();
    setMessage("campaign-message", "Automatically selected " + defaultIds.length + " non-engaged Contacts.");
    return;
  }

  contactAutoSelecting = true;
  updateSelectionCounts();
  setMessage("campaign-message", "Finding the first 10 non-engaged Contacts across the full selected-Account audience...");

  try {
    while (defaultIds.length < 10 && contactCursor && !contactSelectionTouched && runId === contactAutoSelectionRun) {
      const params = new URLSearchParams({
        lookback_days: String(Number(byId("lookback-days")?.value || 90)),
        limit: "100",
        next_records_url: contactCursor,
      });
      const data = await jsonFetch("/api/contacts/search?" + params.toString());
      if (runId !== contactAutoSelectionRun || contactSelectionTouched) return;

      const contactsById = new Map(loadedContacts.map(contact => [contact.id, contact]));
      for (const contact of data.records || []) contactsById.set(contact.id, contact);
      loadedContacts = [...contactsById.values()];
      contactCursor = data.next_records_url || null;
      defaultIds = getDefaultIds();

      selectedContactIds.clear();
      defaultIds.forEach(id => selectedContactIds.add(id));
      if (byId("load-more-contacts")) byId("load-more-contacts").hidden = !contactCursor;
      renderContactRows();
      updateSelectionCounts();
      updateAudienceMetrics();
    }
  } catch (error) {
    if (runId === contactAutoSelectionRun) {
      setMessage("campaign-message", "Automatic selection could not scan the complete audience: " + error.message, true);
    }
  } finally {
    if (runId === contactAutoSelectionRun) {
      contactAutoSelecting = false;
      autoSelectedInitialContacts = true;
      renderContactRows();
      updateSelectionCounts();
      if (!contactSelectionTouched) {
        setMessage("campaign-message", "Automatically selected " + defaultIds.length +
          " non-engaged Contacts" + (defaultIds.length < 10 ? " (all available non-engaged Contacts)" : "") + ".");
      }
    }
  }
}

async function checkSelectedEligibility(channel) {
  if (!selectedContactIds.size) {
    setMessage("campaign-message", "Select at least one contact first.", true);
    return;
  }
  if (checkingEligibilityChannel || contactAutoSelecting) return;
  checkingEligibilityChannel = channel;
  updateSelectionCounts();
  const button = byId(channel === "EMAIL" ? "check-email-eligibility" : "check-call-eligibility");
  const original = button?.textContent;
  if (button) { button.disabled = true; button.textContent = "Checking…"; }
  try {
    const result = await jsonFetch("/api/contacts/eligibility", {
      method: "POST",
      body: JSON.stringify({contact_ids: selectedContactList(), channel, lookback_days: Number(byId("lookback-days")?.value || 90)})
    });
    eligibilityResults[channel] = result;
    const eligibleIds = new Set((result.eligible || []).map(item => item.salesforce_contact_id));
    for (const id of [...selectedContactIds]) {
      if (!eligibleIds.has(id)) selectedContactIds.delete(id);
    }
    if (result.excluded_count > 0) {
      eligibilityResults[channel === "EMAIL" ? "CALL" : "EMAIL"] = null;
    }
    renderContactRows();
    updateSelectionCounts();
    if (result.excluded?.length) {
      const reasons = result.excluded.slice(0, 5).map((item) => (item.name || item.id) + ": " + (item.reasons || []).join(", ")).join(" | ");
      setMessage("campaign-message", result.eligible_count + " eligible · " + result.excluded_count + " excluded. " + reasons, result.eligible_count === 0);
    } else {
      setMessage("campaign-message", "All " + result.eligible_count + " selected contacts passed " + channel.toLowerCase() + " eligibility.");
    }
  } catch (error) {
    setMessage("campaign-message", error.message, true);
  } finally {
    checkingEligibilityChannel = null;
    if (button) { button.disabled = false; button.textContent = original; }
    updateSelectionCounts();
  }
}

function setCampaignChannel(channel) {
  if (byId("campaign-channel")) byId("campaign-channel").value = channel;
  document.querySelectorAll('input[name="campaign-channel"]').forEach((input) => { input.checked = input.value === channel; });
  eligibilityResults = {EMAIL: null, CALL: null};
  renderContactRows();
  updateSelectionCounts();
}

document.querySelectorAll('input[name="campaign-channel"]').forEach((input) => input.addEventListener("change", () => setCampaignChannel(input.value)));
byId("load-contacts")?.addEventListener("click", () => loadContacts(false));
byId("load-more-contacts")?.addEventListener("click", () => loadContacts(true));
byId("campaign-name")?.addEventListener("input", updateSelectionCounts);
byId("lookback-days")?.addEventListener("change", () => {
  if (byId("lookback-display")) byId("lookback-display").value = byId("lookback-days").value + " days";
  eligibilityResults = {EMAIL: null, CALL: null};
  updateSelectionCounts();
});
byId("contact-search")?.addEventListener("input", renderContactRows);
document.querySelectorAll("[data-contact-filter]").forEach((button) => button.addEventListener("click", () => setContactFilter(button.dataset.contactFilter)));
byId("check-email-eligibility")?.addEventListener("click", () => checkSelectedEligibility("EMAIL"));
byId("check-call-eligibility")?.addEventListener("click", () => checkSelectedEligibility("CALL"));
byId("change-accounts")?.addEventListener("click", () => {
  contactSearchGeneration += 1;
  loadingMoreContacts = false;
  if (byId("load-contacts")) byId("load-contacts").innerHTML = "Next: Review contacts <b>→</b>";
  contactAutoSelectionRun += 1;
  contactAutoSelecting = false;
  contactSelectionTouched = false;
  loadedContacts = [];
  selectedContactIds.clear();
  contactCursor = null;
  contactTotal = 0;
  autoSelectedInitialContacts = false;
  contactSearchCompleted = false;
  eligibilityResults = {EMAIL: null, CALL: null};
  if (byId("contact-stage")) byId("contact-stage").hidden = true;
  renderContactRows();
  updateSelectionCounts();
  if (byId("account-selection-panel")) byId("account-selection-panel").scrollIntoView({behavior: "smooth", block: "start"});
});
byId("refresh-contacts")?.addEventListener("click", () => loadContacts(false));
byId("select-all-contacts")?.addEventListener("change", (event) => {
  contactSelectionTouched = true;
  contactAutoSelectionRun += 1;
  contactAutoSelecting = false;
  autoSelectedInitialContacts = true;
  const visible = loadedContacts.filter(contactMatchesFilter);
  for (const contact of visible) {
    const selectionLimit = window.EXISTING_CAMPAIGN_ID ? Math.max(0, Number(window.EXISTING_CAMPAIGN_MAX_CONTACTS || 50) - existingCampaignContactIds.size) : 50;
    if (event.target.checked && !existingCampaignContactIds.has(contact.id) && selectedContactIds.size < selectionLimit) selectedContactIds.add(contact.id);
    else if (!event.target.checked) selectedContactIds.delete(contact.id);
  }
  eligibilityResults = {EMAIL: null, CALL: null};
  renderContactRows();
  updateSelectionCounts();
});

function populateSelect(selectId, field, fallbackLabel) {
  const select = byId(selectId);
  if (!select) return;
  select.replaceChildren();
  const placeholder = document.createElement("option");
  placeholder.value = "";
  placeholder.textContent = fallbackLabel;
  select.appendChild(placeholder);
  const entries = field?.picklist_values || [];
  for (const item of entries) {
    const option = document.createElement("option");
    option.value = item.value;
    option.textContent = item.label || item.value;
    select.appendChild(option);
  }
  select.disabled = !field?.available || entries.length === 0;
  if (!select.disabled && entries.length) {
    const preferred = entries.find((item) => ["planned", "in progress", "email", "call"].includes(String(item.value).toLowerCase()));
    select.value = (preferred || entries[0]).value;
  }
  const label = select.closest("label");
  if (label && field && !field.available) label.classList.add("field-unavailable");
}

async function loadCampaignMetadata() {
  const button = byId("create-campaign");
  if (!button) return;
  try {
    campaignMetadata = await jsonFetch("/api/campaigns/metadata");
    const fields = campaignMetadata.fields || {};
    populateSelect("sf-campaign-type", fields.Type, "Select campaign type");
    populateSelect("sf-campaign-status", fields.Status, "Select campaign status");
    const parentSelect = byId("sf-parent-campaign");
    if (parentSelect) {
      parentSelect.replaceChildren(new Option("No parent campaign", ""));
      for (const item of campaignMetadata.parent_campaigns || []) parentSelect.add(new Option(item.name, item.id));
      parentSelect.disabled = !fields.ParentId?.available;
    }
    populateSelect("sf-campaign-currency", fields.CurrencyIsoCode, "Use Salesforce default currency");
    const memberTypeSelect = byId("sf-campaign-member-record-type");
    if (memberTypeSelect) {
      memberTypeSelect.replaceChildren(new Option("Default member type", ""));
      for (const item of campaignMetadata.campaign_member_record_types || []) memberTypeSelect.add(new Option(item.name, item.id));
      memberTypeSelect.disabled = !fields.CampaignMemberRecordTypeId?.available || !(campaignMetadata.campaign_member_record_types || []).length;
    }
    for (const [fieldName, elementId] of [["BudgetedCost", "sf-budgeted-cost"], ["ActualCost", "sf-actual-cost"], ["ExpectedResponse", "sf-expected-response"], ["ExpectedRevenue", "sf-expected-revenue"], ["NumberSent", "sf-number-sent"], ["StartDate", "sf-campaign-start-date"], ["EndDate", "sf-campaign-end-date"], ["Description", "sf-campaign-description"]]) {
      const control = byId(elementId);
      if (control && fields[fieldName] && !fields[fieldName].available) {
        control.disabled = true;
        control.title = "This Salesforce field is not createable for the connected user.";
      }
    }
    const active = byId("sf-campaign-active");
    if (active) active.disabled = !fields.IsActive?.available;
    if (byId("sf-campaign-owner")) byId("sf-campaign-owner").value = campaignMetadata.campaign_owner || byId("sf-campaign-owner").value;
    setMessage("campaign-message", "");
  } catch (error) {
    setMessage("campaign-message", "Salesforce Campaign fields could not be loaded: " + error.message, true);
  }
}

function buildSalesforceFields() {
  const fields = campaignMetadata?.fields || {};
  const values = {
    Type: byId("sf-campaign-type")?.value,
    Status: byId("sf-campaign-status")?.value,
    IsActive: byId("sf-campaign-active")?.checked,
    StartDate: byId("sf-campaign-start-date")?.value,
    EndDate: byId("sf-campaign-end-date")?.value,
    Description: byId("sf-campaign-description")?.value.trim(),
    ParentId: byId("sf-parent-campaign")?.value,
    CampaignMemberRecordTypeId: byId("sf-campaign-member-record-type")?.value,
    CurrencyIsoCode: byId("sf-campaign-currency")?.value,
    BudgetedCost: byId("sf-budgeted-cost")?.value,
    ActualCost: byId("sf-actual-cost")?.value,
    ExpectedResponse: byId("sf-expected-response")?.value,
    ExpectedRevenue: byId("sf-expected-revenue")?.value,
    NumberSent: byId("sf-number-sent")?.value
  };
  const result = {};
  for (const [key, value] of Object.entries(values)) {
    if (!fields[key]?.available || value === undefined || value === null || value === "") continue;
    if (["BudgetedCost", "ActualCost", "ExpectedResponse", "ExpectedRevenue", "NumberSent"].includes(key)) {
      const numeric = Number(value);
      if (Number.isFinite(numeric)) result[key] = numeric;
    } else result[key] = value;
  }
  return result;
}

// Audience summary logic is defined once above; avoid shadowing its full-audience state.

async function createCampaign() {
  const button = byId("create-campaign");
  if (!button) return;
  const name = byId("campaign-name")?.value.trim() || "";
  const channel = currentChannel();
  if (!name) return setMessage("campaign-message", "Enter a campaign name.", true);
  if (selectedContactIds.size < 1 || selectedContactIds.size > 50) return setMessage("campaign-message", "Select between 1 and 50 contacts.", true);
  const eligibility = eligibilityResults[channel];
  if (!eligibility || eligibility.channel !== channel || eligibility.eligible_count !== selectedContactIds.size) {
    return setMessage("campaign-message", channel === "CALL"
      ? "Run Check calling eligibility and review the results before saving."
      : "Run Check email eligibility and review the results before saving.", true);
  }
  button.disabled = true;
  button.textContent = "Saving campaign…";
  try {
    const payload = {
      name,
      channel,
      contact_ids: selectedContactList(),
      filters: accountFilters(),
      lookback_days: Number(byId("lookback-days")?.value || 90),
      salesforce_fields: buildSalesforceFields()
    };
    const result = await jsonFetch("/api/campaigns", {method: "POST", body: JSON.stringify(payload)});
    setMessage("campaign-message", "Campaign saved with " + result.contacts + " eligible contacts. Opening " + (channel === "CALL" ? "calling" : "email") + " campaigns…");
    if (channel === "CALL") {
      window.location.href = "/calling-campaigns?queue=" + encodeURIComponent(result.id);
    } else {
      window.location.href = "/campaigns?compose=" + encodeURIComponent(result.id);
    }
  } catch (error) {
    setMessage("campaign-message", error.message, true);
  } finally {
    button.disabled = false;
    button.textContent = "Save campaign";
    updateSelectionCounts();
  }
}
byId("create-campaign")?.addEventListener("click", createCampaign);

async function addSelectedContactsToExistingCampaign() {
  const campaignId = window.EXISTING_CAMPAIGN_ID;
  const button = byId("add-selected-contacts");
  if (!campaignId || !button) return;
  const ids = selectedContactList();
  const channel = currentChannel();
  const remainingSlots = Math.max(0, Number(window.EXISTING_CAMPAIGN_MAX_CONTACTS || 50) - existingCampaignContactIds.size);
  if (!ids.length || ids.length > remainingSlots) {
    setMessage("campaign-message", "Select between 1 and " + remainingSlots + " new contacts. Campaigns are limited to 50 contacts in total.", true);
    return;
  }
  const eligibility = eligibilityResults[channel];
  if (!eligibility || eligibility.channel !== channel || eligibility.eligible_count !== ids.length) {
    setMessage("campaign-message", channel === "CALL"
      ? "Run Check calling eligibility and review the results before adding contacts."
      : "Run Check email eligibility and review the results before adding contacts.", true);
    return;
  }
  button.disabled = true;
  button.textContent = "Adding contacts…";
  try {
    const result = await jsonFetch("/api/campaigns/" + encodeURIComponent(campaignId) + "/contacts", {
      method: "POST",
      body: JSON.stringify({
        contact_ids: ids,
        lookback_days: Number(byId("lookback-days")?.value || 90),
        filters: accountFilters()
      })
    });
    setMessage("campaign-message", "Added " + result.added_count + " contacts · already present " + result.already_present_count + " · campaign total " + result.total_contacts + ".");
    window.location.href = "/campaigns/" + encodeURIComponent(campaignId);
  } catch (error) {
    setMessage("campaign-message", error.message, true);
  } finally {
    button.disabled = false;
    button.textContent = "Add selected contacts →";
    updateSelectionCounts();
  }
}
byId("add-selected-contacts")?.addEventListener("click", addSelectedContactsToExistingCampaign);

async function filesToAttachments(files){const result=[];let total=0;for(const file of files){const bytes=new Uint8Array(await file.arrayBuffer());total+=bytes.length;if(result.length>=8||total>2800000)throw new Error("Choose up to 8 files and keep combined attachment size under 2.8 MB.");let binary="";for(let i=0;i<bytes.length;i+=32768)binary+=String.fromCharCode(...bytes.subarray(i,i+32768));result.push({name:file.name,contentType:file.type||"application/octet-stream",contentBytes:btoa(binary)});}return result;}
byId("send-campaign")?.addEventListener("click",async()=>{if(!activeCampaignId)return;const button=byId("send-campaign");button.disabled=true;button.textContent="Sending…";try{const attachments=await filesToAttachments(byId("email-attachments")?.files||[]),split=v=>v.split(",").map(x=>x.trim()).filter(Boolean);const result=await jsonFetch("/api/campaigns/"+encodeURIComponent(activeCampaignId)+"/send",{method:"POST",body:JSON.stringify({subject:byId("email-subject").value,html:byId("email-html").value,cc:split(byId("email-cc").value),bcc:split(byId("email-bcc").value),attachments})});setMessage("send-message","Accepted: "+result.accepted_count+" · Failed: "+result.failed_count+" · Unknown: "+result.unknown_count+" · Salesforce activity sync failures: "+result.salesforce_activity_sync_failed);await loadSavedCampaigns();}catch(error){setMessage("send-message",error.message,true);}finally{button.disabled=false;button.textContent="Send through Outlook";}});
async function loadSavedCampaigns(){
 const root=byId("saved-campaigns");if(!root)return;
 try{
  const items=await jsonFetch("/api/campaigns");root.innerHTML="";
  if(byId("metric-campaigns"))byId("metric-campaigns").textContent=items.length;
  if(!items.length){root.textContent="No campaigns saved yet.";return;}
  for(const item of items){
   const row=document.createElement("div");row.className="campaign-row";
   const icon=document.createElement("div");icon.className="campaign-icon";icon.textContent=item.channel==="CALL"?"☎":"✉";
   const meta=document.createElement("div");meta.className="campaign-meta";
   const name=document.createElement("strong");name.textContent=item.name;
   const sub=document.createElement("small");sub.textContent=item.channel+" · "+item.contacts+" contacts";
   meta.append(name,sub);
   const status=document.createElement("span");status.className="tag";status.textContent=item.status;
   const action=document.createElement("a");action.className="button button-light";action.textContent="Manage";
   action.href="/campaigns/"+encodeURIComponent(item.id);
   row.append(icon,meta,status,action);root.appendChild(row);
  }
 }catch(error){root.textContent=error.message;}
}
byId("refresh-campaigns")?.addEventListener("click",loadSavedCampaigns);
async function checkOutlook(){if(byId("outlook-status-text"))byId("outlook-status-text").textContent="Checking…";try{const r=await jsonFetch("/api/integrations/outlook/status");if(byId("outlook-status-text"))byId("outlook-status-text").textContent=r.connected?"Connected: "+r.sender_email:r.error;return r;}catch(error){if(byId("outlook-status-text"))byId("outlook-status-text").textContent=error.message;return {connected:false};}}
byId("check-outlook")?.addEventListener("click",checkOutlook);
async function checkReply(){if(byId("reply-status-text"))byId("reply-status-text").textContent="Checking…";try{const r=await jsonFetch("/api/integrations/reply/status");if(byId("reply-status-text"))byId("reply-status-text").textContent=r.connected?"Connected to Reply.io":r.error;return r;}catch(error){if(byId("reply-status-text"))byId("reply-status-text").textContent=error.message;return {connected:false};}}
byId("check-reply")?.addEventListener("click",checkReply);
function localDateInput(date){const offset=date.getTimezoneOffset();return new Date(date.getTime()-offset*60000).toISOString().slice(0,10);}
if(byId("reply-since")&&byId("reply-until")){const today=new Date(),from=new Date(today);from.setDate(from.getDate()-7);byId("reply-until").value=localDateInput(today);byId("reply-since").value=localDateInput(from);}
byId("sync-reply")?.addEventListener("click",async()=>{const button=byId("sync-reply"),since=byId("reply-since").value,until=byId("reply-until").value;if(!since||!until||since>until)return setMessage("reply-sync-message","Choose a valid date range.",true);button.disabled=true;button.textContent="Syncing…";try{const from=new Date(since+"T00:00:00Z").toISOString(),to=new Date(until+"T23:59:59Z").toISOString();const r=await jsonFetch("/api/integrations/reply/sync?since="+encodeURIComponent(from)+"&until="+encodeURIComponent(to),{method:"POST"});setMessage("reply-sync-message","Rows: "+r.received+" · synced: "+r.synced+" · unmatched: "+r.unmatched+" · ambiguous: "+r.ambiguous+" · failed: "+r.failed+" · duplicates: "+r.duplicates);}catch(error){setMessage("reply-sync-message",error.message,true);}finally{button.disabled=false;button.textContent="Sync Reply activities to Salesforce";}});
function setReportMetric(id,value){if(byId(id))byId(id).textContent=value??0;}
function renderReportTimeline(items){
 const root=byId("report-timeline");if(!root)return;root.replaceChildren();
 if(!items?.length){root.innerHTML='<div class="empty-block">No activity in this reporting period.</div>';return;}
 const max=Math.max(1,...items.map(x=>(x.outlook||0)+(x.reply||0)+(x.orum||0)));
 for(const item of items){
  const row=document.createElement("div");row.className="timeline-row";
  const date=document.createElement("strong");date.textContent=item.date;
  const bars=document.createElement("div");bars.className="timeline-bars";
  for(const [key,label] of [["outlook","Outlook"],["reply","Reply.io"],["orum","Orum"]]){
   const value=Number(item[key]||0);const bar=document.createElement("div");bar.className="timeline-bar "+key;
   bar.style.width=Math.max(value?2:0,(value/max)*100)+"%";bar.title=label+": "+value;bars.appendChild(bar);
  }
  const total=document.createElement("span");total.textContent=String((item.outlook||0)+(item.reply||0)+(item.orum||0))+" events";
  row.append(date,bars,total);root.appendChild(row);
 }
}
function renderBreakdown(rootId,items,key,title){
 const root=byId(rootId);if(!root)return;root.replaceChildren();
 if(!items?.length){root.innerHTML='<div class="empty-block">No events in this period.</div>';return;}
 const max=Math.max(1,...items.map(x=>Number(x.events||0)));
 for(const item of items){
  const row=document.createElement("div");row.className="breakdown-row";
  const label=document.createElement("span");label.textContent=item[key]||"Unknown";
  const track=document.createElement("div");track.className="breakdown-track";
  const bar=document.createElement("div");bar.className="breakdown-fill";bar.style.width=(Number(item.events||0)/max*100)+"%";track.appendChild(bar);
  const count=document.createElement("strong");count.textContent=String(item.events||0);
  row.append(label,track,count);root.appendChild(row);
 }
}
let campaignPerformanceRows = [];

function appendPerformanceCell(row, value, className) {
  const cell = document.createElement("td");
  if (className) cell.className = className;
  cell.textContent = value === undefined || value === null || value === "" ? "—" : String(value);
  row.appendChild(cell);
  return cell;
}

function renderCampaignPerformance() {
  const root = byId("report-campaigns");
  if (!root) return;
  const query = (byId("report-campaign-search")?.value || "").trim().toLowerCase();
  const visible = campaignPerformanceRows.filter(item => [
    item.name, item.source, item.team, item.channel, item.owner_name, item.created_by_name
  ].some(value => String(value || "").toLowerCase().includes(query)));
  const counter = byId("report-campaign-count");
  if (counter) counter.textContent = visible.length + " of " + campaignPerformanceRows.length + " campaigns";
  root.replaceChildren();

  if (!visible.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 9;
    cell.className = "empty";
    cell.textContent = campaignPerformanceRows.length ? "No campaigns match this search." : "No Campaign Manager or Salesforce campaigns were found.";
    row.appendChild(cell);
    root.appendChild(row);
    return;
  }

  for (const item of visible) {
    const row = document.createElement("tr");
    const campaignCell = document.createElement("td");
    campaignCell.className = "campaign-report-name";
    const campaignLink = document.createElement("a");
    campaignLink.textContent = item.name || "Unnamed campaign";
    if (item.local_campaign_id) {
      campaignLink.href = "/campaigns/" + encodeURIComponent(item.local_campaign_id);
    } else if (item.salesforce_url) {
      campaignLink.href = item.salesforce_url;
      campaignLink.target = "_blank";
      campaignLink.rel = "noopener noreferrer";
    } else {
      campaignLink.removeAttribute("href");
    }
    campaignCell.appendChild(campaignLink);
    const subtitle = document.createElement("small");
    subtitle.textContent = item.channel === "EMAIL" ? "Email campaign"
      : item.channel === "CALL" ? "Calling campaign"
      : (item.channel || "Salesforce campaign");
    campaignCell.appendChild(subtitle);
    row.appendChild(campaignCell);

    const sourceCell = appendPerformanceCell(row, item.source || "—");
    const sourceBadge = document.createElement("span");
    sourceBadge.className = "tag " + (item.source === "Salesforce" ? "tag-success" : "tag-neutral");
    sourceBadge.textContent = item.source || "—";
    sourceCell.textContent = "";
    sourceCell.appendChild(sourceBadge);

    appendPerformanceCell(row, item.team || "—");

    const ownerCell = document.createElement("td");
    const ownerName = document.createElement("strong");
    ownerName.textContent = item.owner_name || item.created_by_name || "—";
    ownerCell.appendChild(ownerName);
    const ownerSub = document.createElement("small");
    if (item.owner_email) ownerSub.textContent = item.owner_email;
    else if (item.created_by_name && item.created_by_name !== item.owner_name) ownerSub.textContent = "Created by " + item.created_by_name;
    else ownerSub.textContent = item.source === "Salesforce" ? "Salesforce owner" : "Campaign Manager owner";
    ownerCell.appendChild(ownerSub);
    row.appendChild(ownerCell);

    const membersCell = document.createElement("td");
    const memberTotal = document.createElement("strong");
    memberTotal.textContent = String(item.member_count ?? item.contact_count ?? 0);
    membersCell.appendChild(memberTotal);
    const memberSub = document.createElement("small");
    memberSub.textContent = (item.contact_count ?? 0) + " contacts · " + (item.lead_count ?? 0) + " leads";
    membersCell.appendChild(memberSub);
    row.appendChild(membersCell);

    const outcomeCell = document.createElement("td");
    const outcomePrimary = document.createElement("strong");
    outcomePrimary.textContent = item.outcome_primary || "0 responses";
    outcomeCell.appendChild(outcomePrimary);
    const outcomeSub = document.createElement("small");
    outcomeSub.textContent = item.outcome_secondary || "0 sent · No activity";
    outcomeCell.appendChild(outcomeSub);
    row.appendChild(outcomeCell);

    const statusCell = document.createElement("td");
    const statusBadge = document.createElement("span");
    statusBadge.className = "tag " + (["completed","planned","active"].includes(String(item.salesforce_status || "").toLowerCase()) ? "tag-success" : "tag-neutral");
    statusBadge.textContent = item.salesforce_status || "—";
    statusCell.appendChild(statusBadge);
    row.appendChild(statusCell);

    appendPerformanceCell(row, item.cadence_status || "—");
    const created = item.created_at ? new Date(item.created_at) : null;
    appendPerformanceCell(row, created && !Number.isNaN(created.getTime()) ? created.toLocaleDateString("en-GB") : "—");
    root.appendChild(row);
  }
}

async function loadReports(){
 const root=byId("report-campaigns");if(!root)return;
 const period=byId("report-period")?.value||"30d";
 const button=byId("refresh-reports");if(button){button.disabled=true;button.textContent="Loading…";}
 try{
  const data=await jsonFetch("/api/reports/analytics?period="+encodeURIComponent(period));
  const s=data.summary||{};
  setReportMetric("r-campaigns",s.campaign_count);
  setReportMetric("r-active-campaigns","Active: "+(s.active_campaign_count||0));
  setReportMetric("r-accounts",s.account_count);
  setReportMetric("r-contacts","Contacts: "+(s.contact_count||0));
  setReportMetric("r-accepted",s.email_accepted);
  setReportMetric("r-failed","Failed: "+(s.email_failed||0));
  setReportMetric("r-unknown",s.email_unknown);
  setReportMetric("r-opened",s.email_opened);
  setReportMetric("r-clicked","Clicks: "+(s.email_clicked||0));
  setReportMetric("r-replied",s.email_replied);
  setReportMetric("r-bounced","Bounces: "+(s.email_bounced||0));
  setReportMetric("r-call-events",s.call_events);
  setReportMetric("r-call-completed","Completed: "+(s.call_completed||0));
  setReportMetric("r-cadence-runs",s.cadence_runs);
  setReportMetric("r-cadence-accepted","Accepted: "+(s.cadence_accepted||0));
  if(byId("report-updated"))byId("report-updated").textContent="Updated "+new Date().toLocaleTimeString();
  if(byId("report-export"))byId("report-export").href="/api/reports/export.csv?period="+encodeURIComponent(period);
  campaignPerformanceRows = data.campaign_performance || data.campaigns || [];
  renderCampaignPerformance();
  if(byId("report-salesforce-error")) {
    const error = data.salesforce_campaign_error;
    byId("report-salesforce-error").textContent = error
      ? "Existing Salesforce campaigns could not be loaded: " + error
      : "";
  }
  renderReportTimeline(data.timeline||[]);
  renderBreakdown("report-providers",data.providers||[],"provider");
  renderBreakdown("report-event-types",data.event_types||[],"event_type");
  const activities=byId("report-activities");activities.replaceChildren();
  for(const item of data.recent_activities||[]){
   const row=document.createElement("tr");
   for(const value of [new Date(item.event_at).toLocaleString(),item.provider,item.event_type,item.contact_email||item.contact_id,item.sync_status])addReportCell(row,value);
   activities.appendChild(row);
  }
  if(!(data.recent_activities||[]).length)activities.innerHTML='<tr><td colspan="5" class="empty">No recent activity.</td></tr>';
  const runs=byId("report-runs");runs.replaceChildren();
  const names=new Map((data.campaigns||[]).map(item=>[item.id,item.name]));
  for(const run of data.cadence_runs||[]){
   const row=document.createElement("tr");
   for(const value of [names.get(run.campaign_id)||run.campaign_id,run.run_number,run.status,run.accepted_count,run.failed_count,run.unknown_count,new Date(run.started_at).toLocaleString()])addReportCell(row,value);
   runs.appendChild(row);
  }
  if(!(data.cadence_runs||[]).length)runs.innerHTML='<tr><td colspan="7" class="empty">No cadence runs in this period.</td></tr>';
 }catch(error){
  campaignPerformanceRows=[];
  renderCampaignPerformance();
  if(byId("report-salesforce-error"))byId("report-salesforce-error").textContent=error.message;
 }finally{if(button){button.disabled=false;button.textContent="Refresh analytics";}}
}
byId("report-campaign-search")?.addEventListener("input",renderCampaignPerformance);
function addReportCell(row,value){const cell=document.createElement("td");cell.textContent=value??"—";row.appendChild(cell);return cell;}
byId("refresh-reports")?.addEventListener("click",loadReports);
byId("report-period")?.addEventListener("change",loadReports);
initDiscoveryMultiSelects();loadSavedCampaigns();loadReports();loadFilterOptions();loadCampaignMetadata();updateSelectionCounts();updateAudienceMetrics();