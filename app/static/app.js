async function jsonFetch(url, options={}){const response=await fetch(url,{headers:{"Content-Type":"application/json",...(options.headers||{})},...options});const data=await response.json().catch(()=>({}));if(!response.ok)throw new Error(typeof(data.detail||data.message)==="string"?(data.detail||data.message):JSON.stringify(data.detail||data.message));return data;}
const byId=id=>document.getElementById(id), selectedAccountIds=new Set(), selectedContactIds=new Set();
let accountCursor=null,contactCursor=null,accountTotal=0,contactTotal=0,activeCampaignId=null,autoSelectedInitialContacts=false,lookbackDays=90;
function setMessage(id,message,error=false){const el=byId(id);if(el){el.textContent=message||"";el.classList.toggle("error",error);}}
function accountFilters(){return {industry:byId("industry")?.value||"",industry_group:byId("industry-group")?.value||"",team:byId("team")?.value||"",campaign_type:byId("campaign-type")?.value||"",country:byId("country")?.value||"",state:byId("state")?.value||"",time_zone:byId("time-zone")?.value||"",hq_region:byId("hq-region")?.value||""};}
function accountSummary(){
 if(byId("account-summary"))byId("account-summary").textContent=accountTotal+" matching account(s) · "+selectedAccountIds.size+" selected";
 if(byId("selected-account-count"))byId("selected-account-count").textContent=String(selectedAccountIds.size);
 if(byId("load-contacts"))byId("load-contacts").disabled=selectedAccountIds.size===0;
 if(byId("account-selection-note"))byId("account-selection-note").textContent=selectedAccountIds.size+" account(s) selected. Load their contacts to continue.";
}
let loadedAccountRows=[];
function applyAccountListFilters(){
 const search=(byId("account-search")?.value||"").trim().toLowerCase();
 const state=(byId("state-list-filter")?.value||"").trim().toLowerCase();
 const zone=(byId("time-zone-list-filter")?.value||"").trim().toLowerCase();
 const hq=(byId("hq-region-list-filter")?.value||"").trim().toLowerCase();
 let visible=0;
 document.querySelectorAll("#account-rows tr[data-account-id]").forEach(row=>{
   const match=(!search||row.dataset.search.includes(search))&&(!state||row.dataset.state.includes(state))&&(!zone||row.dataset.zone.includes(zone))&&(!hq||row.dataset.hq.includes(hq));
   row.hidden=!match;if(match)visible++;
 });
 if(byId("account-filter-summary"))byId("account-filter-summary").textContent=visible+" visible account(s) on this page";
}
function renderAccount(row){
 const tr=document.createElement("tr");tr.dataset.accountId=row.id;
 tr.dataset.search=[row.name,row.industry,row.industry_group,row.country,row.state,row.time_zone,row.hq_region].filter(Boolean).join(" ").toLowerCase();
 tr.dataset.state=String(row.state||"").toLowerCase();tr.dataset.zone=String(row.time_zone||"").toLowerCase();tr.dataset.hq=String(row.hq_region||"").toLowerCase();
 const td=document.createElement("td"),check=document.createElement("input");check.type="checkbox";check.checked=selectedAccountIds.has(row.id);check.setAttribute("aria-label","Select "+(row.name||"account"));
 check.addEventListener("change",()=>{if(check.checked)selectedAccountIds.add(row.id);else selectedAccountIds.delete(row.id);accountSummary();});
 td.appendChild(check);tr.appendChild(td);
 for(const value of [row.name,row.industry,row.industry_group,row.country,row.state,row.time_zone,row.hq_region,row.contact_count]){
   const cell=document.createElement("td");cell.textContent=value||"—";tr.appendChild(cell);
 }
 return tr;
}
async function loadFilterOptions(){if(!byId("country"))return;try{const result=await jsonFetch("/api/accounts/filter-options?country="+encodeURIComponent(byId("country")?.value||""));const ids={industries:"industries-list",industry_groups:"industry-groups-list",teams:"teams-list",campaign_types:"campaign-types-list",countries:"countries-list",states:"states-list",time_zones:"time-zones-list",hq_regions:"hq-regions-list"};for(const [key,id] of Object.entries(ids)){const list=byId(id);if(!list)continue;list.replaceChildren();for(const value of result[key]||[]){const option=document.createElement("option");option.value=value;list.appendChild(option);}}}catch(error){setMessage("discovery-message","Filter suggestions unavailable: "+error.message,true);}}
async function loadAccounts(next=false){
 const button=byId("search-accounts"),rows=byId("account-rows");if(!rows)return;
 if(!next){rows.innerHTML="";selectedAccountIds.clear();accountCursor=null;accountTotal=0;loadedAccountRows=[];}
 button.disabled=true;button.textContent="Searching…";setMessage("discovery-message","");
 try{
  const params=new URLSearchParams(next?{next_records_url:accountCursor||""}:{...accountFilters(),sort_by:byId("account-sort-by")?.value||"name",sort_order:byId("account-sort-order")?.value||"ASC"});
  const data=await jsonFetch("/api/accounts/overview?"+params);if(!next)accountTotal=data.total_size||0;
  loadedAccountRows.push(...(data.records||[]));
  for(const account of data.records||[])rows.appendChild(renderAccount(account));
  if(!rows.children.length)rows.innerHTML='<tr><td colspan="9" class="empty">No matching accounts.</td></tr>';
  accountCursor=data.next_records_url||null;byId("load-more-accounts").hidden=!accountCursor;byId("select-all-accounts").checked=false;
  accountSummary();applyAccountListFilters();await loadFilterOptions();updateAudienceMetrics();
 }catch(error){setMessage("discovery-message",error.message,true);}
 finally{button.disabled=false;button.textContent="Find accounts";}
}
byId("search-accounts")?.addEventListener("click",()=>loadAccounts(false));
byId("account-sort-by")?.addEventListener("change",()=>loadAccounts(false));
byId("account-sort-order")?.addEventListener("change",()=>loadAccounts(false));
byId("load-more-accounts")?.addEventListener("click",()=>loadAccounts(true));
byId("country")?.addEventListener("change",loadFilterOptions);
["account-search","state-list-filter","time-zone-list-filter","hq-region-list-filter"].forEach(id=>byId(id)?.addEventListener("input",applyAccountListFilters));
byId("clear-account-filters")?.addEventListener("click",()=>{["account-search","state-list-filter","time-zone-list-filter","hq-region-list-filter"].forEach(id=>{if(byId(id))byId(id).value="";});applyAccountListFilters();});
byId("prompt-example")?.addEventListener("click",()=>{if(byId("campaign-prompt"))byId("campaign-prompt").value="Technology companies in the US and UK, with no recent engagement in the last 90 days.";});
byId("reset-discovery-filters")?.addEventListener("click",()=>{["team","campaign-type","country","industry-group","industry","state","time-zone","hq-region"].forEach(id=>{if(byId(id))byId(id).value="";});if(byId("lookback-days"))byId("lookback-days").value="90";loadFilterOptions();});
byId("select-all-accounts")?.addEventListener("change",event=>{const checked=event.target.checked;document.querySelectorAll("#account-rows tr[data-account-id]:not([hidden])").forEach(row=>{const box=row.querySelector('input[type="checkbox"]');if(box)box.checked=checked;if(checked)selectedAccountIds.add(row.dataset.accountId);else selectedAccountIds.delete(row.dataset.accountId);});accountSummary();});
byId("parse-campaign-prompt")?.addEventListener("click",async()=>{const button=byId("parse-campaign-prompt"),prompt=byId("campaign-prompt")?.value.trim();if(!prompt)return setMessage("ai-prompt-message","Describe the audience first.",true);button.disabled=true;button.textContent="Generating…";try{const f=await jsonFetch("/api/campaigns/parse",{method:"POST",body:JSON.stringify({prompt})});const map={industry:(f.industries||[]).join(", "),"industry-group":(f.industryGroups||[]).join(", "),team:f.team||"","campaign-type":f.campaignType||"",country:(f.countries||[]).join(", "),state:(f.states||[]).join(", "),"time-zone":(f.timeZones||[]).join(", "),"hq-region":(f.hqRegions||[]).join(", ")};for(const [id,value] of Object.entries(map))if(byId(id))byId(id).value=value;lookbackDays=Number(f.lookbackDays||90);if(byId("lookback-days"))byId("lookback-days").value=lookbackDays;setMessage("ai-prompt-message","Filters generated. Review them, then search Salesforce accounts.");await loadFilterOptions();}catch(error){setMessage("ai-prompt-message",error.message,true);}finally{button.disabled=false;button.textContent="Generate filters";}});

let loadedContacts = [];
let contactFilter = "all";
let eligibilityResults = {EMAIL: null, CALL: null};
let campaignMetadata = null;

function currentChannel() {
  return byId("campaign-channel")?.value || "EMAIL";
}

function selectedContactList() {
  return [...selectedContactIds];
}

function contactIsEmailEligible(contact) {
  const email = String(contact.email || "").trim();
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)
    && contact.email_opt_out === false
    && !contact.engaged;
}

function contactIsCallEligible(contact) {
  return Boolean(String(contact.mobile_phone || "").trim())
    && contact.do_not_call === false
    && !contact.engaged;
}

function updateAudienceMetrics() {
  if (byId("audience-accounts")) byId("audience-accounts").textContent = accountTotal ? accountTotal.toLocaleString() : (loadedAccountRows.length ? loadedAccountRows.length.toLocaleString() : "—");
  if (byId("audience-contacts")) byId("audience-contacts").textContent = contactTotal ? contactTotal.toLocaleString() : (loadedContacts.length ? loadedContacts.length.toLocaleString() : "—");
  if (!loadedContacts.length) return;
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
  if (byId("contact-count")) byId("contact-count").textContent = total.toLocaleString() + " contacts";
  if (byId("selected-count")) byId("selected-count").textContent = count + " selected";
  if (byId("contact-selection-summary")) byId("contact-selection-summary").textContent = count + " contacts selected · Maximum 50 per campaign";
  if (byId("batch-count")) byId("batch-count").textContent = count + " / 50";
  if (byId("contact-results-summary")) byId("contact-results-summary").textContent = loadedContacts.length.toLocaleString() + " loaded of " + total.toLocaleString() + " matching contacts";
  if (byId("contact-activity-window")) byId("contact-activity-window").textContent = (Number(byId("lookback-days")?.value || 90)) + " days";
  if (byId("eligibility-lookback")) byId("eligibility-lookback").textContent = String(Number(byId("lookback-days")?.value || 90));
  if (byId("create-campaign")) { const fields = campaignMetadata?.fields || {}; const metaReady = Boolean(campaignMetadata?.object_createable) && (!fields.Type?.available || Boolean(byId("sf-campaign-type")?.value)) && (!fields.Status?.available || Boolean(byId("sf-campaign-status")?.value)); byId("create-campaign").disabled = count === 0 || count > 50 || !byId("campaign-name")?.value.trim() || !metaReady; }
  if (byId("load-contacts")) byId("load-contacts").disabled = selectedAccountIds.size === 0;
  document.querySelectorAll("#contact-rows input[type=checkbox]").forEach((box) => {
    if (!box.checked) box.disabled = count >= 50;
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
  if (query && ![contact.name, contact.email, contact.account_name, contact.title].some((value) => String(value || "").toLowerCase().includes(query))) return false;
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
  box.checked = selectedContactIds.has(contact.id);
  box.disabled = selectedContactIds.size >= 50 && !box.checked;
  box.setAttribute("aria-label", "Select " + (contact.name || "contact"));
  box.addEventListener("change", () => {
    if (box.checked) selectedContactIds.add(contact.id);
    else selectedContactIds.delete(contact.id);
    eligibilityResults = {EMAIL: null, CALL: null};
    updateSelectionCounts();
  });
  selectCell.appendChild(box);
  tr.appendChild(selectCell);

  const contactCell = document.createElement("td");
  const name = document.createElement("strong");
  name.textContent = contact.name || "Unnamed contact";
  const title = document.createElement("small");
  title.className = "contact-secondary";
  title.textContent = contact.title || "Salesforce Contact";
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
  if (!next) {
    rows.replaceChildren();
    loadedContacts = [];
    selectedContactIds.clear();
    contactCursor = null;
    contactTotal = 0;
    autoSelectedInitialContacts = false;
    eligibilityResults = {EMAIL: null, CALL: null};
    stage.hidden = false;
    setContactFilter("all");
    stage.scrollIntoView({behavior: "smooth", block: "start"});
  }
  if (!selectedAccountIds.size) {
    setMessage("campaign-message", "Select at least one Account before loading Contacts.", true);
    return;
  }
  const params = new URLSearchParams();
  params.set("lookback_days", String(Number(byId("lookback-days")?.value || 90)));
  params.set("limit", "100");
  if (next) params.set("next_records_url", contactCursor || "");
  else params.set("account_ids", [...selectedAccountIds].join(","));
  try {
    const data = await jsonFetch("/api/contacts/search?" + params);
    if (!next) contactTotal = data.total_size || 0;
    const pageContacts = data.records || [];
    const byIdMap = new Map(loadedContacts.map((item) => [item.id, item]));
    for (const item of pageContacts) byIdMap.set(item.id, item);
    loadedContacts = [...byIdMap.values()];
    if (!autoSelectedInitialContacts) {
      for (const item of pageContacts.filter((contact) => !contact.engaged).slice(0, 10)) selectedContactIds.add(item.id);
      autoSelectedInitialContacts = true;
    }
    contactCursor = data.next_records_url || null;
    if (byId("load-more-contacts")) byId("load-more-contacts").hidden = !contactCursor;
    renderContactRows();
    updateSelectionCounts();
    updateAudienceMetrics();
    if (byId("step-contacts")) byId("step-contacts").classList.add("active");
    setMessage("campaign-message", "");
  } catch (error) {
    setMessage("campaign-message", error.message, true);
  }
}

async function checkSelectedEligibility(channel) {
  if (!selectedContactIds.size) {
    setMessage("campaign-message", "Select at least one contact first.", true);
    return;
  }
  const button = byId(channel === "EMAIL" ? "check-email-eligibility" : "check-call-eligibility");
  const original = button?.textContent;
  if (button) { button.disabled = true; button.textContent = "Checking…"; }
  try {
    const result = await jsonFetch("/api/contacts/eligibility", {
      method: "POST",
      body: JSON.stringify({contact_ids: selectedContactList(), channel, lookback_days: Number(byId("lookback-days")?.value || 90)})
    });
    eligibilityResults[channel] = result;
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
    if (button) { button.disabled = false; button.textContent = original; }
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
});
byId("contact-search")?.addEventListener("input", renderContactRows);
document.querySelectorAll("[data-contact-filter]").forEach((button) => button.addEventListener("click", () => setContactFilter(button.dataset.contactFilter)));
byId("check-email-eligibility")?.addEventListener("click", () => checkSelectedEligibility("EMAIL"));
byId("check-call-eligibility")?.addEventListener("click", () => checkSelectedEligibility("CALL"));
byId("change-accounts")?.addEventListener("click", () => {
  if (byId("contact-stage")) byId("contact-stage").hidden = true;
  if (byId("account-selection-panel")) byId("account-selection-panel").scrollIntoView({behavior: "smooth", block: "start"});
});
byId("refresh-contacts")?.addEventListener("click", () => loadContacts(false));
byId("select-all-contacts")?.addEventListener("change", (event) => {
  const visible = loadedContacts.filter(contactMatchesFilter);
  for (const contact of visible) {
    if (event.target.checked && selectedContactIds.size < 50) selectedContactIds.add(contact.id);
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

function updateAudienceMetrics() {
  if (byId("audience-accounts")) byId("audience-accounts").textContent = accountTotal ? accountTotal.toLocaleString() : (loadedAccountRows.length ? loadedAccountRows.length.toLocaleString() : "—");
  if (byId("audience-contacts")) byId("audience-contacts").textContent = contactTotal ? contactTotal.toLocaleString() : (loadedContacts.length ? loadedContacts.length.toLocaleString() : "—");
  if (!loadedContacts.length) return;
  const engaged = loadedContacts.filter((item) => item.engaged).length;
  if (byId("audience-engaged")) byId("audience-engaged").textContent = engaged.toLocaleString();
  if (byId("audience-not-engaged")) byId("audience-not-engaged").textContent = (loadedContacts.length - engaged).toLocaleString();
  if (byId("audience-email-activity")) byId("audience-email-activity").textContent = loadedContacts.filter((item) => item.email_engaged).length.toLocaleString();
  if (byId("audience-call-activity")) byId("audience-call-activity").textContent = loadedContacts.filter((item) => item.call_engaged).length.toLocaleString();
  if (byId("audience-other-activity")) byId("audience-other-activity").textContent = loadedContacts.filter((item) => item.task_engaged).length.toLocaleString();
}

async function createCampaign() {
  const button = byId("create-campaign");
  if (!button) return;
  const name = byId("campaign-name")?.value.trim() || "";
  const channel = currentChannel();
  if (!name) return setMessage("campaign-message", "Enter a campaign name.", true);
  if (selectedContactIds.size < 1 || selectedContactIds.size > 50) return setMessage("campaign-message", "Select between 1 and 50 contacts.", true);
  button.disabled = true;
  button.textContent = "Validating eligibility…";
  try {
    const eligibility = await jsonFetch("/api/contacts/eligibility", {
      method: "POST",
      body: JSON.stringify({contact_ids: selectedContactList(), channel, lookback_days: Number(byId("lookback-days")?.value || 90)})
    });
    if (eligibility.excluded_count > 0) {
      eligibilityResults[channel] = eligibility;
      updateSelectionCounts();
      const reasons = (eligibility.excluded || []).slice(0, 6).map((item) => (item.name || item.id) + ": " + (item.reasons || []).join(", ")).join(" | ");
      throw new Error(eligibility.eligible_count + " eligible and " + eligibility.excluded_count + " excluded. Review the eligibility reasons: " + reasons);
    }
    button.textContent = "Saving campaign…";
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
  root.replaceChildren();
  for(const item of data.campaigns||[]){
   const row=document.createElement("tr");
   const nameCell=addReportCell(row,item.name);
   const link=document.createElement("a");link.href="/campaigns/"+encodeURIComponent(item.id);link.textContent=item.name;nameCell.textContent="";nameCell.appendChild(link);
   for(const value of [item.channel,item.status,item.contact_count,item.account_count,item.email_accepted,item.email_failed,item.call_completed,item.cadence_status||"—"])addReportCell(row,value);
   root.appendChild(row);
  }
  if(!(data.campaigns||[]).length)root.innerHTML='<tr><td colspan="9" class="empty">No campaigns in this reporting range.</td></tr>';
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
 }catch(error){root.innerHTML="";const row=document.createElement("tr"),cell=document.createElement("td");cell.colSpan=9;cell.className="empty";cell.textContent=error.message;row.appendChild(cell);root.appendChild(row);}
 finally{if(button){button.disabled=false;button.textContent="Refresh analytics";}}
}
function addReportCell(row,value){const cell=document.createElement("td");cell.textContent=value??"—";row.appendChild(cell);return cell;}
byId("refresh-reports")?.addEventListener("click",loadReports);
byId("report-period")?.addEventListener("change",loadReports);
loadSavedCampaigns();loadReports();loadFilterOptions();loadCampaignMetadata();updateSelectionCounts();updateAudienceMetrics();