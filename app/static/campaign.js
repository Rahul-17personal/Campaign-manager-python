const id=window.CAMPAIGN_ID;
const el=(name)=>document.getElementById(name);
async function api(url, options={}) {
  const response=await fetch(url,{headers:{"Content-Type":"application/json",...(options.headers||{})},...options});
  const data=await response.json().catch(()=>({}));
  if(!response.ok){const d=data.detail||data.message||data.error||"Request failed";throw new Error(typeof d==="string"?d:JSON.stringify(d));}
  return data;
}
function message(target,text,error=false){const node=el(target);if(node){node.textContent=text||"";node.classList.toggle("error",error);}}
function fmt(value){if(!value)return "—";const d=new Date(value);return Number.isNaN(d.getTime())?String(value):d.toLocaleString();}
function addCell(row,value){const td=document.createElement("td");td.textContent=value??"—";row.appendChild(td);return td;}
function setVisible(id,visible){if(el(id))el(id).hidden=!visible;}
let detail=null;

async function loadCampaign(){
  try{
    detail=await api("/api/campaigns/"+encodeURIComponent(id));
    const c=detail.campaign;
    el("campaign-title").textContent=c.name;
    el("campaign-subtitle").textContent=c.channel+" campaign · created "+fmt(c.created_at);
    el("campaign-status").textContent=c.status;
    el("m-contacts").textContent=c.contact_count;
    el("m-accounts").textContent=c.associated_account_count;
    el("m-accepted").textContent=c.email_accepted_count;
    el("m-calls").textContent=c.call_completed_count;
    el("edit-name").value=c.name;
    el("edit-channel").value=c.channel;
    el("edit-lookback").value=c.lookback_days;
    el("edit-filters").value=JSON.stringify(c.filters||{},null,2);
    setVisible("restore-campaign",c.status==="ARCHIVED");
    setVisible("archive-campaign",c.status!=="ARCHIVED");
    setVisible("manual-email-panel",c.channel==="EMAIL");
    setVisible("cadence-panel",c.channel==="EMAIL");
    setVisible("orum-export",c.channel==="CALL");
    if(c.channel==="CALL")el("orum-export").href="/api/campaigns/"+encodeURIComponent(id)+"/orum.csv";
    renderContacts(detail.contacts||[]);
    renderActivities(detail.activities||[]);
    renderUnknown(detail.contacts||[]);
    if(c.cadence)loadCadence();
    else {el("cadence-status").textContent="Not scheduled";el("cadence-runs").innerHTML='<tr><td colspan="8" class="empty">No cadence runs yet.</td></tr>';}
    message("campaign-error","");
  }catch(e){message("campaign-error",e.message,true);}
}
function renderContacts(contacts){
  const body=el("campaign-contacts");body.replaceChildren();
  for(const contact of contacts){
    const row=document.createElement("tr");row.dataset.contactId=contact.salesforce_contact_id;
    const keep=addCell(row,"");
    const checkbox=document.createElement("input");checkbox.type="checkbox";checkbox.checked=true;
    const protectedContact=["ACCEPTED","UNKNOWN","SENDING"].includes(contact.email_status)||contact.call_status==="COMPLETED";
    checkbox.disabled=protectedContact;
    checkbox.setAttribute("aria-label","Keep "+contact.name);
    keep.appendChild(checkbox);
    addCell(row,contact.name||"Unnamed contact");addCell(row,contact.account_name);
    addCell(row,contact.email);addCell(row,contact.mobile_phone);
    addCell(row,contact.email_status);addCell(row,contact.call_status);
    addCell(row,contact.last_error||contact.call_result);
    if(protectedContact)row.classList.add("protected-row");
    body.appendChild(row);
  }
  if(!contacts.length)body.innerHTML='<tr><td colspan="8" class="empty">This campaign has no contacts.</td></tr>';
  el("contact-edit-summary").textContent=contacts.length+" saved contacts · only unprocessed contacts can be removed.";
}
el("save-campaign")?.addEventListener("click",async()=>{
  const button=el("save-campaign");button.disabled=true;
  try{
    let filters;try{filters=JSON.parse(el("edit-filters").value||"{}");}catch{throw new Error("Filter JSON is invalid.");}
    const result=await api("/api/campaigns/"+encodeURIComponent(id),{method:"PATCH",body:JSON.stringify({
      name:el("edit-name").value.trim(),lookback_days:Number(el("edit-lookback").value),filters
    })});
    message("edit-message","Saved "+result.name+".");
    await 
let candidateContacts=[];
const selectedNewContactIds=new Set();

function updateAddContactCount(){
  const count=selectedNewContactIds.size;
  if(el("add-contact-count"))el("add-contact-count").textContent=count+" selected · "+((detail?.contacts||[]).length+count)+"/50 total";
  if(el("add-selected-contacts"))el("add-selected-contacts").disabled=count===0||((detail?.contacts||[]).length+count)>50;
}
function renderCandidateContacts(items){
  candidateContacts=items||[];
  const body=el("add-contact-results");body.replaceChildren();
  const existing=new Set((detail?.contacts||[]).map(item=>item.salesforce_contact_id));
  for(const item of candidateContacts){
    const row=document.createElement("tr");
    const selection=addCell(row,"");
    const checkbox=document.createElement("input");
    checkbox.type="checkbox";
    checkbox.checked=selectedNewContactIds.has(item.id);
    const alreadyAdded=existing.has(item.id);
    const reachedLimit=(detail?.contacts||[]).length+selectedNewContactIds.size>=50&&!checkbox.checked;
    checkbox.disabled=alreadyAdded||reachedLimit;
    checkbox.setAttribute("aria-label","Add "+(item.name||"contact"));
    checkbox.addEventListener("change",()=>{
      if(checkbox.checked)selectedNewContactIds.add(item.id);else selectedNewContactIds.delete(item.id);
      renderCandidateContacts(candidateContacts);updateAddContactCount();
    });
    selection.appendChild(checkbox);
    addCell(row,item.name);
    addCell(row,item.account_name);
    addCell(row,item.email);
    addCell(row,item.mobile_phone);
    addCell(row,item.engaged?"Recent activity":"No recent activity");
    const channel=detail?.campaign?.channel||"EMAIL";
    const eligible=channel==="EMAIL"
      ? Boolean(item.email)&&item.email_opt_out===false&&!item.engaged
      : Boolean(item.mobile_phone)&&item.do_not_call===false&&!item.engaged;
    addCell(row,alreadyAdded?"Already in campaign":eligible?"Potentially eligible":"Needs review");
    body.appendChild(row);
  }
  if(!candidateContacts.length)body.innerHTML='<tr><td colspan="7" class="empty">No matching contacts. Try a different name or email.</td></tr>';
  updateAddContactCount();
}
async function searchAdditionalContacts(){
  const term=el("add-contact-search").value.trim();
  if(!term)return message("add-contact-message","Enter a name or email to search.",true);
  const button=el("search-add-contacts");button.disabled=true;button.textContent="Searching…";
  try{
    const params=new URLSearchParams({search:term,lookback_days:String(detail?.campaign?.lookback_days||90),limit:"100"});
    const result=await api("/api/contacts/search?"+params.toString());
    selectedNewContactIds.clear();
    renderCandidateContacts(result.records||[]);
    message("add-contact-message","Found "+(result.total_size||0)+" visible Salesforce contacts. Final eligibility is checked when adding.");
  }catch(e){message("add-contact-message",e.message,true);}
  finally{button.disabled=false;button.textContent="Search contacts";}
}
el("search-add-contacts")?.addEventListener("click",searchAdditionalContacts);
el("add-contact-search")?.addEventListener("keydown",event=>{if(event.key==="Enter"){event.preventDefault();searchAdditionalContacts();}});
el("add-selected-contacts")?.addEventListener("click",async()=>{
  const button=el("add-selected-contacts");button.disabled=true;button.textContent="Validating…";
  try{
    const current=(detail?.contacts||[]).map(item=>item.salesforce_contact_id);
    const merged=[...new Set([...current,...selectedNewContactIds])];
    const result=await api("/api/campaigns/"+encodeURIComponent(id),{method:"PATCH",body:JSON.stringify({contact_ids:merged})});
    selectedNewContactIds.clear();
    message("add-contact-message","Added contacts. Campaign now contains "+result.contacts+" contacts.");
    await loadCampaign();
  }catch(e){message("add-contact-message",e.message,true);}
  finally{button.textContent="Add selected contacts";updateAddContactCount();}
});

loadCampaign();
  }catch(e){message("edit-message",e.message,true);}finally{button.disabled=false;}
});
el("save-contacts")?.addEventListener("click",async()=>{
  const button=el("save-contacts");button.disabled=true;
  try{
    const ids=[...document.querySelectorAll("#campaign-contacts tr[data-contact-id]")].filter(row=>row.querySelector("input")?.checked).map(row=>row.dataset.contactId);
    const result=await api("/api/campaigns/"+encodeURIComponent(id),{method:"PATCH",body:JSON.stringify({contact_ids:ids})});
    message("contact-message","Updated campaign audience to "+result.contacts+" contacts.");
    await loadCampaign();
  }catch(e){message("contact-message",e.message,true);}finally{button.disabled=false;}
});
el("archive-campaign")?.addEventListener("click",async()=>{
  if(!confirm("Archive this campaign? Its local history remains available."))return;
  try{await api("/api/campaigns/"+encodeURIComponent(id),{method:"DELETE"});message("edit-message","Campaign archived.");await loadCampaign();}catch(e){message("edit-message",e.message,true);}
});
el("restore-campaign")?.addEventListener("click",async()=>{
  try{await api("/api/campaigns/"+encodeURIComponent(id),{method:"PATCH",body:JSON.stringify({status:"READY"})});message("edit-message","Campaign restored.");await loadCampaign();}catch(e){message("edit-message",e.message,true);}
});
el("sync-campaign")?.addEventListener("click",async()=>{
  const button=el("sync-campaign");button.disabled=true;
  try{const result=await api("/api/campaigns/"+encodeURIComponent(id)+"/sync-salesforce",{method:"POST"});message("edit-message","Salesforce sync status: "+result.sync_status);await loadCampaign();}catch(e){message("edit-message",e.message,true);}finally{button.disabled=false;}
});

async function convertFiles(files){
  const output=[];let bytesTotal=0;
  for(const file of files){
    const bytes=new Uint8Array(await file.arrayBuffer());bytesTotal+=bytes.length;
    if(output.length>=8||bytesTotal>2800000)throw new Error("Maximum 8 files and 2.8 MB combined.");
    let binary="";for(let i=0;i<bytes.length;i+=32768)binary+=String.fromCharCode(...bytes.subarray(i,i+32768));
    output.push({name:file.name,contentType:file.type||"application/octet-stream",contentBytes:btoa(binary)});
  }
  return output;
}
const split=(value)=>(value||"").split(",").map(item=>item.trim()).filter(Boolean);
el("detail-send")?.addEventListener("click",async()=>{
  const button=el("detail-send");button.disabled=true;button.textContent="Sending…";
  try{
    const attachments=await convertFiles(el("detail-attachments").files);
    const result=await api("/api/campaigns/"+encodeURIComponent(id)+"/send",{method:"POST",body:JSON.stringify({
      subject:el("detail-email-subject").value,html:el("detail-email-html").value,
      cc:split(el("detail-email-cc").value),bcc:split(el("detail-email-bcc").value),attachments
    })});
    message("detail-send-message","Accepted "+result.accepted_count+" · failed "+result.failed_count+" · unknown "+result.unknown_count+" · Salesforce Task sync failures "+result.salesforce_activity_sync_failed);
    await loadCampaign();
  }catch(e){message("detail-send-message",e.message,true);}finally{button.disabled=false;button.textContent="Send through Outlook";}
});

function dateInput(date){const local=new Date(date.getTime()-date.getTimezoneOffset()*60000);return local.toISOString().slice(0,10);}
if(el("cad-start-date"))el("cad-start-date").value=dateInput(new Date());
function renderCadence(cadence,runs){
  if(!cadence){el("cadence-status").textContent="Not scheduled";setVisible("pause-cadence",false);setVisible("resume-cadence",false);setVisible("cancel-cadence",false);return;}
  el("cadence-status").textContent=cadence.status;
  el("cad-frequency").value=cadence.frequency;el("cad-interval").value=cadence.interval;
  el("cad-send-time").value=cadence.send_time;el("cad-time-zone").value=cadence.time_zone;
  el("cad-start-date").value=cadence.start_date;el("cad-max-runs").value=cadence.max_runs;
  document.querySelectorAll("#cad-days input").forEach(box=>box.checked=(cadence.days_of_week||[]).includes(Number(box.value)));
  if(cadence.email_config){
    el("cad-subject").value=cadence.email_config.subject||"";
    el("cad-html").value=cadence.email_config.html||"";
    el("cad-cc").value=(cadence.email_config.cc||[]).join(", ");
    el("cad-bcc").value=(cadence.email_config.bcc||[]).join(", ");
  }
  el("cadence-next-run").textContent="Run "+cadence.run_count+" of "+cadence.max_runs+" · next run: "+fmt(cadence.next_run_at)+(cadence.last_run_error?" · "+cadence.last_run_error:"");
  setVisible("pause-cadence",cadence.status==="ACTIVE");
  setVisible("resume-cadence",["PAUSED","FAILED"].includes(cadence.status));
  setVisible("cancel-cadence",!["CANCELLED","COMPLETED","RUNNING"].includes(cadence.status));
  const body=el("cadence-runs");body.replaceChildren();
  for(const run of runs||[]){
    const row=document.createElement("tr");
    for(const value of [run.run_number,run.status,run.attempted_count,run.accepted_count,run.failed_count,run.skipped_count,run.unknown_count,fmt(run.started_at)])addCell(row,value);
    body.appendChild(row);
  }
  if(!(runs||[]).length)body.innerHTML='<tr><td colspan="8" class="empty">No cadence runs yet.</td></tr>';
}
async function loadCadence(){
  try{const result=await api("/api/campaigns/"+encodeURIComponent(id)+"/cadence");renderCadence(result.cadence,result.runs);}catch(e){message("cadence-message",e.message,true);}
}
el("save-cadence")?.addEventListener("click",async()=>{
  const button=el("save-cadence");button.disabled=true;button.textContent="Saving…";
  try{
    const attachments=await convertFiles(el("cad-attachments").files);
    const days=[...document.querySelectorAll("#cad-days input:checked")].map(box=>Number(box.value));
    const payload={
      frequency:el("cad-frequency").value,interval:Number(el("cad-interval").value),days_of_week:days,
      send_time:el("cad-send-time").value,time_zone:el("cad-time-zone").value.trim(),
      start_date:el("cad-start-date").value,max_runs:Number(el("cad-max-runs").value),
      subject:el("cad-subject").value,html:el("cad-html").value,
      cc:split(el("cad-cc").value),bcc:split(el("cad-bcc").value),attachments
    };
    const result=await api("/api/campaigns/"+encodeURIComponent(id)+"/cadence",{method:"POST",body:JSON.stringify(payload)});
    message("cadence-message",result.message);
    await loadCadence();
  }catch(e){message("cadence-message",e.message,true);}finally{button.disabled=false;button.textContent="Save / replace cadence";}
});
async function cadenceAction(action){
  try{const result=await api("/api/campaigns/"+encodeURIComponent(id)+"/cadence",{method:"PATCH",body:JSON.stringify({action})});message("cadence-message",result.message);await loadCadence();}catch(e){message("cadence-message",e.message,true);}
}
el("pause-cadence")?.addEventListener("click",()=>cadenceAction("pause"));
el("resume-cadence")?.addEventListener("click",()=>cadenceAction("resume"));
el("cancel-cadence")?.addEventListener("click",()=>{if(confirm("Cancel this cadence?"))cadenceAction("cancel");});

function renderUnknown(contacts){
  const root=el("unknown-deliveries");root.replaceChildren();
  const unknown=(contacts||[]).filter(item=>["UNKNOWN","SENDING"].includes(item.email_status));
  if(!unknown.length){root.innerHTML='<div class="empty-block">No uncertain deliveries.</div>';return;}
  for(const contact of unknown){
    const row=document.createElement("div");row.className="reconcile-row";
    const info=document.createElement("div");info.className="campaign-meta";
    const name=document.createElement("strong");name.textContent=contact.name||contact.email;
    const details=document.createElement("small");details.textContent=(contact.email||"No email")+" · "+(contact.last_error||"Check Outlook Sent Items");
    info.append(name,details);
    const accepted=document.createElement("button");accepted.className="button button-light";accepted.textContent="Confirm sent";
    accepted.addEventListener("click",()=>reconcile(contact.salesforce_contact_id,"ACCEPTED"));
    const notSent=document.createElement("button");notSent.className="button button-primary";notSent.textContent="Confirm not sent";
    notSent.addEventListener("click",()=>reconcile(contact.salesforce_contact_id,"NOT_SENT"));
    row.append(info,accepted,notSent);root.appendChild(row);
  }
}
async function reconcile(contactId,outcome){
  const promptText=outcome==="ACCEPTED"?"Confirm this message appears in Outlook Sent Items.":"Confirm you checked Outlook Sent Items and this message was not sent.";
  if(!confirm(promptText))return;
  try{await api("/api/campaigns/"+encodeURIComponent(id)+"/contacts/"+encodeURIComponent(contactId)+"/reconcile-delivery",{method:"POST",body:JSON.stringify({outcome,note:"Reconciled by campaign owner after checking Outlook Sent Items."})});await loadCampaign();}catch(e){message("campaign-error",e.message,true);}
}
function renderActivities(items){
  const body=el("campaign-activity");body.replaceChildren();
  for(const item of items||[]){
    const row=document.createElement("tr");
    for(const value of [fmt(item.event_at),item.provider,item.event_type,item.contact_email||item.salesforce_contact_id,item.sync_status,item.salesforce_task_id,item.error])addCell(row,value);
    body.appendChild(row);
  }
  if(!(items||[]).length)body.innerHTML='<tr><td colspan="7" class="empty">No provider activity yet.</td></tr>';
}
loadCampaign();
