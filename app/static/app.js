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
function updateSelectionCounts(){if(byId("contact-count"))byId("contact-count").textContent=contactTotal+" contacts";if(byId("selected-count"))byId("selected-count").textContent=selectedContactIds.size+" selected";if(byId("excluded-count"))byId("excluded-count").textContent=document.querySelectorAll("#contact-rows tr[data-engaged=true]").length+" engaged on this page";if(byId("create-campaign"))byId("create-campaign").disabled=selectedContactIds.size===0||selectedContactIds.size>50||!byId("campaign-name").value.trim();document.querySelectorAll("#contact-rows input[type=checkbox]").forEach(box=>{if(!box.checked)box.disabled=selectedContactIds.size>=50;});}
function renderContact(contact){const tr=document.createElement("tr");tr.dataset.engaged=String(Boolean(contact.engaged));tr.dataset.contactId=contact.id;tr.dataset.emailOptOut=String(contact.email_opt_out);tr.dataset.dnc=String(contact.do_not_call);const select=document.createElement("td"),box=document.createElement("input");box.type="checkbox";box.checked=selectedContactIds.has(contact.id);box.disabled=selectedContactIds.size>=50&&!box.checked;box.addEventListener("change",()=>{if(box.checked)selectedContactIds.add(contact.id);else selectedContactIds.delete(contact.id);updateSelectionCounts();});select.appendChild(box);tr.appendChild(select);const name=document.createElement("td");name.textContent=contact.name||"Unnamed contact";tr.appendChild(name);for(const value of [contact.account_name,contact.email,contact.mobile_phone]){const td=document.createElement("td");td.textContent=value||"—";tr.appendChild(td);}const engagement=document.createElement("td"),tag=document.createElement("span");tag.className=contact.engaged?"tag tag-warning":"tag";tag.textContent=contact.engaged?"Recent activity":"No recent activity";engagement.appendChild(tag);tr.appendChild(engagement);const flags=document.createElement("td");flags.textContent=byId("campaign-channel").value==="EMAIL"?(contact.email_opt_out===false?"Email allowed":contact.email_opt_out===true?"Opted out":"Opt-out unknown"):(contact.do_not_call===false?"Calling allowed":contact.do_not_call===true?"Do Not Call":"DNC unknown");tr.appendChild(flags);return tr;}
async function loadContacts(next=false){const stage=byId("contact-stage"),rows=byId("contact-rows");if(!stage)return;if(!next){rows.innerHTML="";selectedContactIds.clear();contactCursor=null;contactTotal=0;autoSelectedInitialContacts=false;stage.hidden=false;setMessage("campaign-message","");}const params=new URLSearchParams();params.set("lookback_days",String(Number(byId("lookback-days")?.value||90)));if(next)params.set("next_records_url",contactCursor||"");else{params.set("account_ids",[...selectedAccountIds].join(","));params.set("limit","100");}try{const data=await jsonFetch("/api/contacts/search?"+params);if(!next)contactTotal=data.total_size||0;const contacts=data.records||[];if(!autoSelectedInitialContacts){for(const item of contacts.filter(x=>!x.engaged).slice(0,10))selectedContactIds.add(item.id);autoSelectedInitialContacts=true;}for(const contact of contacts)rows.appendChild(renderContact(contact));if(!rows.children.length)rows.innerHTML='<tr><td colspan="7" class="empty">No contacts matched the selected accounts.</td></tr>';contactCursor=data.next_records_url||null;byId("load-more-contacts").hidden=!contactCursor;updateSelectionCounts();}catch(error){setMessage("campaign-message",error.message,true);}}
byId("load-contacts")?.addEventListener("click",()=>loadContacts(false));byId("load-more-contacts")?.addEventListener("click",()=>loadContacts(true));byId("campaign-name")?.addEventListener("input",updateSelectionCounts);
byId("campaign-channel")?.addEventListener("change",()=>document.querySelectorAll("#contact-rows tr[data-contact-id]").forEach(tr=>{const cell=tr.lastElementChild,e=tr.dataset.emailOptOut,d=tr.dataset.dnc;if(cell)cell.textContent=byId("campaign-channel").value==="EMAIL"?(e==="false"?"Email allowed":e==="true"?"Opted out":"Opt-out unknown"):(d==="false"?"Calling allowed":d==="true"?"Do Not Call":"DNC unknown");}));
async function createCampaign(){const button=byId("create-campaign");button.disabled=true;button.textContent="Validating…";try{const data=await jsonFetch("/api/campaigns",{method:"POST",body:JSON.stringify({name:byId("campaign-name").value.trim(),channel:byId("campaign-channel").value,contact_ids:[...selectedContactIds],filters:accountFilters(),lookback_days:Number(byId("lookback-days")?.value||90)})});activeCampaignId=data.id;setMessage("campaign-message","Campaign created with "+data.contacts+" contacts. Campaign ID: "+data.id);if(data.channel==="EMAIL"){byId("send-panel").hidden=false;await checkOutlook();}else{byId("send-panel").hidden=true;const sync=await jsonFetch("/api/campaigns/"+encodeURIComponent(data.id)+"/sync-salesforce",{method:"POST"});setMessage("campaign-message","Calling campaign saved and Salesforce sync is "+sync.sync_status+". Download the Orum CSV from Saved campaigns.");}await loadSavedCampaigns();byId("campaigns").scrollIntoView({behavior:"smooth",block:"start"});}catch(error){setMessage("campaign-message",error.message,true);}finally{button.textContent="Create campaign";updateSelectionCounts();}}
byId("create-campaign")?.addEventListener("click",createCampaign);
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
loadSavedCampaigns();loadReports();loadFilterOptions();