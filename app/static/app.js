async function jsonFetch(url, options={}) {
  const response = await fetch(url, {headers: {"Content-Type":"application/json"}, ...options});
  const data = await response.json().catch(()=>({}));
  if (!response.ok) throw new Error(data.detail || data.message || "Request failed");
  return data;
}
const byId = (id) => document.getElementById(id);
const selectedAccountIds = new Set();
const selectedContactIds = new Set();
let accountCursor = null;
let contactCursor = null;
let accountTotal = 0;
let contactTotal = 0;
let activeCampaignId = null;
let autoSelectedInitialContacts = false;

function setMessage(id, message, isError=false) {
  const el=byId(id); if(!el) return;
  el.textContent=message; el.classList.toggle("error",isError);
}
function accountFilters() {
  return {industry:byId("industry")?.value||"",country:byId("country")?.value||"",state:byId("state")?.value||"",time_zone:byId("time-zone")?.value||"",hq_region:byId("hq-region")?.value||""};
}
function accountSummary() {
  const el=byId("account-summary");
  if(el) el.textContent=accountTotal+" matching account(s) · "+selectedAccountIds.size+" selected";
  if(byId("load-contacts")) byId("load-contacts").disabled=selectedAccountIds.size===0;
}
function renderAccount(row) {
  const tr=document.createElement("tr"); tr.dataset.accountId=row.id;
  const checkCell=document.createElement("td"), check=document.createElement("input");
  check.type="checkbox"; check.checked=selectedAccountIds.has(row.id); check.setAttribute("aria-label","Select "+(row.name||"account"));
  check.addEventListener("change",()=>{if(check.checked) selectedAccountIds.add(row.id); else selectedAccountIds.delete(row.id); accountSummary();});
  checkCell.appendChild(check); tr.appendChild(checkCell);
  for(const value of [row.name,row.industry,row.country,row.state,row.time_zone,row.hq_region]){
    const td=document.createElement("td"); td.textContent=value||"—"; tr.appendChild(td);
  }
  return tr;
}
async function loadAccounts(next=false) {
  const button=byId("search-accounts"), rows=byId("account-rows");
  if(!rows) return;
  if(!next){rows.innerHTML="";selectedAccountIds.clear();accountCursor=null;accountTotal=0;}
  button.disabled=true; button.textContent="Searching…"; setMessage("discovery-message","");
  try {
    const params=new URLSearchParams(next ? {next_records_url:accountCursor||""} : accountFilters());
    const data=await jsonFetch("/api/accounts/overview?"+params.toString());
    if(!next) accountTotal=data.total_size||0;
    for(const item of data.records||[]) rows.appendChild(renderAccount(item));
    if(!rows.children.length) rows.innerHTML='<tr><td colspan="7" class="empty">No matching accounts.</td></tr>';
    accountCursor=data.next_records_url||null;
    byId("load-more-accounts").hidden=!accountCursor;
    byId("select-all-accounts").checked=false;
    accountSummary();
  } catch(error) {setMessage("discovery-message",error.message,true);}
  finally {button.disabled=false;button.textContent="Search accounts";}
}
byId("search-accounts")?.addEventListener("click",()=>loadAccounts(false));
byId("load-more-accounts")?.addEventListener("click",()=>loadAccounts(true));
byId("select-all-accounts")?.addEventListener("change",(event)=>{
  const checked=event.target.checked;
  document.querySelectorAll("#account-rows tr[data-account-id]").forEach(row=>{
    const box=row.querySelector("input[type=checkbox]");
    if(box) box.checked=checked;
    const accountId=row.dataset.accountId;
    if(checked) selectedAccountIds.add(accountId); else selectedAccountIds.delete(accountId);
  });
  accountSummary();
});
function updateSelectionCounts() {
  if(byId("contact-count")) byId("contact-count").textContent=contactTotal+" contacts";
  if(byId("selected-count")) byId("selected-count").textContent=selectedContactIds.size+" selected";
  if(byId("excluded-count")) byId("excluded-count").textContent=document.querySelectorAll("#contact-rows tr[data-engaged=true]").length+" engaged on this page";
  if(byId("create-campaign")) byId("create-campaign").disabled=selectedContactIds.size===0 || selectedContactIds.size>50 || !byId("campaign-name").value.trim();
  document.querySelectorAll("#contact-rows input[type=checkbox]").forEach(box=>{if(!box.checked) box.disabled=selectedContactIds.size>=50;});
}
function renderContact(contact) {
  const tr=document.createElement("tr"); tr.dataset.engaged=String(Boolean(contact.engaged)); tr.dataset.contactId=contact.id; tr.dataset.emailOptOut=String(contact.email_opt_out); tr.dataset.dnc=String(contact.do_not_call);
  const first=document.createElement("td"), checkbox=document.createElement("input");
  checkbox.type="checkbox"; checkbox.checked=selectedContactIds.has(contact.id); checkbox.disabled=selectedContactIds.size>=50&&!checkbox.checked;
  checkbox.addEventListener("change",()=>{
    if(checkbox.checked) selectedContactIds.add(contact.id); else selectedContactIds.delete(contact.id);
    updateSelectionCounts();
  });
  first.appendChild(checkbox);tr.appendChild(first);
  const name=document.createElement("td"); name.textContent=contact.name||"Unnamed contact";tr.appendChild(name);
  for(const value of [contact.account_name,contact.email,contact.mobile_phone]){
    const td=document.createElement("td");td.textContent=value||"—";tr.appendChild(td);
  }
  const engagement=document.createElement("td");engagement.innerHTML="";
  const tag=document.createElement("span");tag.className=contact.engaged?"tag tag-warning":"tag";tag.textContent=contact.engaged?"Recent activity":"No recent activity";engagement.appendChild(tag);tr.appendChild(engagement);
  const flags=document.createElement("td");
  const channel=byId("campaign-channel")?.value||"EMAIL";
  const flagText=channel==="EMAIL"
    ? (contact.email_opt_out===false?"Email allowed":contact.email_opt_out===true?"Opted out":"Opt-out unknown")
    : (contact.do_not_call===false?"Calling allowed":contact.do_not_call===true?"Do Not Call":"DNC unknown");
  flags.textContent=flagText;tr.appendChild(flags);
  return tr;
}
async function loadContacts(next=false) {
  const stage=byId("contact-stage"), rows=byId("contact-rows");
  if(!stage) return;
  if(!next){
    rows.innerHTML="";selectedContactIds.clear();contactCursor=null;contactTotal=0;autoSelectedInitialContacts=false;
    stage.hidden=false;setMessage("campaign-message","");
  }
  const params=new URLSearchParams();
  if(next) params.set("next_records_url",contactCursor||"");
  else {params.set("account_ids",[...selectedAccountIds].join(","));params.set("limit","100");}
  try {
    const data=await jsonFetch("/api/contacts/search?"+params.toString());
    if(!next) contactTotal=data.total_size||0;
    const contacts=data.records||[];
    if(!autoSelectedInitialContacts){
      for(const contact of contacts.filter(item=>!item.engaged).slice(0,10)) selectedContactIds.add(contact.id);
      autoSelectedInitialContacts=true;
    }
    for(const contact of contacts) rows.appendChild(renderContact(contact));
    if(!rows.children.length) rows.innerHTML='<tr><td colspan="7" class="empty">No contacts matched the selected accounts.</td></tr>';
    contactCursor=data.next_records_url||null;
    byId("load-more-contacts").hidden=!contactCursor;
    updateSelectionCounts();
  } catch(error) {setMessage("campaign-message",error.message,true);}
}
byId("load-contacts")?.addEventListener("click",()=>loadContacts(false));
byId("load-more-contacts")?.addEventListener("click",()=>loadContacts(true));
byId("campaign-name")?.addEventListener("input",updateSelectionCounts);
byId("campaign-channel")?.addEventListener("change",()=>{
  document.querySelectorAll("#contact-rows tr[data-contact-id]").forEach(tr=>{
    const id=tr.dataset.contactId;
    const cell=tr.lastElementChild;
    const emailOptOut=tr.dataset.emailOptOut;
    const dnc=tr.dataset.dnc;
    if(cell) cell.textContent=byId("campaign-channel").value==="EMAIL"
      ? (emailOptOut==="false"?"Email allowed":emailOptOut==="true"?"Opted out":"Opt-out unknown")
      : (dnc==="false"?"Calling allowed":dnc==="true"?"Do Not Call":"DNC unknown");
  });
});
async function createCampaign() {
  const button=byId("create-campaign");button.disabled=true;button.textContent="Validating…";
  try {
    const data=await jsonFetch("/api/campaigns",{method:"POST",body:JSON.stringify({
      name:byId("campaign-name").value.trim(),channel:byId("campaign-channel").value,
      contact_ids:[...selectedContactIds],filters:accountFilters()
    })});
    activeCampaignId=data.id;
    setMessage("campaign-message","Campaign created with "+data.contacts+" contacts. Campaign ID: "+data.id,false);
    if(data.channel==="EMAIL") byId("send-panel").hidden=false;
    else {
      byId("send-panel").hidden=true;
      const sync=await jsonFetch("/api/campaigns/"+encodeURIComponent(data.id)+"/sync-salesforce",{method:"POST"});
      setMessage("campaign-message","Calling campaign saved and Salesforce sync is "+sync.sync_status+". Orum export: /api/campaigns/"+data.id+"/orum.csv",false);
    }
    await loadSavedCampaigns();
    byId("campaigns").scrollIntoView({behavior:"smooth",block:"start"});
  } catch(error) {
    setMessage("campaign-message",error.message,true);
    if(error && error.message && error.message.includes("Selection did not pass")) setMessage("campaign-message","One or more selected contacts failed the latest eligibility check. Review the API response and remove excluded contacts.",true);
  } finally {button.textContent="Create campaign";updateSelectionCounts();}
}
byId("create-campaign")?.addEventListener("click",createCampaign);
byId("send-campaign")?.addEventListener("click",async()=>{
  if(!activeCampaignId)return;
  const button=byId("send-campaign");button.disabled=true;button.textContent="Sending…";
  try{
    const result=await jsonFetch("/api/campaigns/"+encodeURIComponent(activeCampaignId)+"/send",{method:"POST",body:JSON.stringify({subject:byId("email-subject").value,html:byId("email-html").value})});
    setMessage("send-message","Outlook accepted: "+result.accepted_count+" · Failed: "+result.failed_count,false);
    await loadSavedCampaigns();
  }catch(error){setMessage("send-message",error.message,true);}
  finally{button.disabled=false;button.textContent="Send through Outlook";}
});
async function loadSavedCampaigns() {
  const root=byId("saved-campaigns");if(!root)return;
  try{
    const campaigns=await jsonFetch("/api/campaigns");root.innerHTML="";
    byId("metric-campaigns").textContent=campaigns.length;
    if(!campaigns.length){root.textContent="No campaigns saved yet.";return;}
    for(const campaign of campaigns){
      const row=document.createElement("div");row.className="campaign-row";
      const icon=document.createElement("div");icon.className="campaign-icon";icon.textContent=campaign.channel==="CALL"?"☎":"✉";
      const meta=document.createElement("div");meta.className="campaign-meta";
      const name=document.createElement("strong");name.textContent=campaign.name;
      const sub=document.createElement("small");sub.textContent=campaign.channel+" · "+campaign.contacts+" contacts";
      meta.append(name,sub);
      const status=document.createElement("span");status.className="tag";status.textContent=campaign.status;
      const action=document.createElement("a");action.className="button button-light";action.textContent=campaign.channel==="CALL"?"Orum CSV":"Open";
      action.href=campaign.channel==="CALL"?"/api/campaigns/"+encodeURIComponent(campaign.id)+"/orum.csv":"#contact-stage";
      row.append(icon,meta,status,action);root.appendChild(row);
    }
  }catch(error){root.textContent=error.message;}
}
byId("refresh-campaigns")?.addEventListener("click",loadSavedCampaigns);
async function loadReports() {
  const root=byId("report-campaigns");if(!root)return;
  try {
    const data=await jsonFetch("/api/reports/summary");
    byId("r-campaigns").textContent=data.campaign_count;byId("r-contacts").textContent=data.contact_count;
    byId("r-accepted").textContent=data.email_accepted;byId("r-failed").textContent=data.email_failed;
    root.innerHTML="";
    for(const item of data.campaigns){const row=document.createElement("div");row.className="campaign-row";const meta=document.createElement("div");meta.className="campaign-meta";const name=document.createElement("strong");name.textContent=item.name;const sub=document.createElement("small");sub.textContent=item.channel+" · "+item.contacts+" contacts";meta.append(name,sub);const status=document.createElement("span");status.className="tag";status.textContent=item.status;row.append(meta,status);root.appendChild(row);}
    if(!data.campaigns.length)root.textContent="No campaigns have been saved yet.";
  } catch(error){root.textContent=error.message;}
}
byId("refresh-reports")?.addEventListener("click",loadReports);
loadSavedCampaigns();loadReports();
