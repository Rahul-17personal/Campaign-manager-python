(() => {
  const root = document.getElementById("campaign-library");
  if (!root) return;

  const channel = root.dataset.channel || "EMAIL";
  const isCalling = channel === "CALL";
  const list = document.getElementById("campaign-card-list");
  const countLabel = document.getElementById("library-count");
  const messageNode = document.getElementById("library-message");
  const $ = (id) => document.getElementById(id);
  let campaigns = [];
  let activeCampaignId = null;
  let activeCampaign = null;
  let attachments = [];
  let activeTab = "compose";

  async function api(url, options = {}) {
    const response = await fetch(url, {
      cache: "no-store",
      headers: {"Content-Type": "application/json", ...(options.headers || {})},
      ...options,
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      const detail = data.detail || data.message || data.error || "Request failed.";
      throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    }
    return data;
  }

  function setMessage(message, error = false) {
    if (!messageNode) return;
    messageNode.textContent = message || "";
    messageNode.hidden = !message;
    messageNode.classList.toggle("error", error);
    messageNode.classList.toggle("success", Boolean(message) && !error);
  }

  function textElement(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    node.textContent = text ?? "";
    return node;
  }

  function formatDate(value) {
    if (!value) return "—";
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString();
  }

  function statusDescription(campaign) {
    if (campaign.sync_status === "COMPLETED") return ["Synced to Salesforce", "success"];
    if (campaign.sync_status === "PARTIAL") return ["Partially synced", "warning"];
    if (campaign.sync_status === "FAILED") return ["Salesforce sync failed", "danger"];
    return ["Saved · pending Salesforce sync", "pending"];
  }

  function buildCampaignCard(campaign) {
    const card = document.createElement("article");
    card.className = "saved-campaign-card";

    const main = document.createElement("div");
    main.className = "saved-campaign-main";
    const icon = textElement("span", "saved-campaign-icon", isCalling ? "☎" : "✉");
    const info = document.createElement("div");
    info.className = "saved-campaign-info";
    const title = textElement("h3", "", campaign.name);
    const meta = document.createElement("div");
    meta.className = "saved-campaign-meta";
    const metaItems = [
      (campaign.contacts ?? 0) + " contacts",
      (campaign.associated_accounts ?? 0) + " accounts",
      formatDate(campaign.created_at),
    ];
    metaItems.forEach((value) => meta.appendChild(textElement("span", "", value)));
    info.append(title, meta);
    main.append(icon, info);

    const stats = document.createElement("div");
    stats.className = "saved-campaign-stats";
    if (isCalling) {
      stats.append(
        statChip("Ready", campaign.call_ready ?? 0),
        statChip("Completed", campaign.call_completed ?? 0),
        statChip("Failed", campaign.call_failed ?? 0)
      );
    } else {
      stats.append(
        statChip("Ready", campaign.email_ready ?? 0),
        statChip("Accepted", campaign.email_accepted ?? 0),
        statChip("Uncertain", campaign.email_unknown ?? 0)
      );
    }

    if (campaign.cadence) {
      const cadence = campaign.cadence;
      const strip = document.createElement("div");
      strip.className = "campaign-cadence-strip";
      const summary = document.createElement("div");
      summary.className = "campaign-cadence-summary";
      const cadenceLabel = String(cadence.frequency || "Scheduled").toLowerCase() + " · " + String(cadence.status || "").toLowerCase();
      summary.appendChild(textElement("strong", "", "◷ " + cadenceLabel));
      summary.appendChild(textElement("small", "", "Run " + (cadence.run_count || 0) + " of " + (cadence.max_runs || 0) + " · Next: " + (cadence.next_run_at ? formatDate(cadence.next_run_at) : "not scheduled") + (cadence.time_zone ? " · " + cadence.time_zone : "")));
      strip.appendChild(summary);
      const cadenceActions = document.createElement("div");
      cadenceActions.className = "campaign-cadence-actions";
      if (cadence.status === "ACTIVE") {
        cadenceActions.appendChild(cadenceButton(campaign.id, "pause", "Ⅱ Pause"));
        cadenceActions.appendChild(cadenceButton(campaign.id, "cancel", "× Cancel"));
      } else if (["PAUSED", "FAILED"].includes(cadence.status)) {
        cadenceActions.appendChild(cadenceButton(campaign.id, "resume", "▶ Resume"));
        cadenceActions.appendChild(cadenceButton(campaign.id, "cancel", "× Cancel"));
      }
      if (cadenceActions.childElementCount) strip.appendChild(cadenceActions);
      card.appendChild(strip);
    }

    const actions = document.createElement("div");
    actions.className = "saved-campaign-actions";
    const status = statusDescription(campaign);
    const badge = textElement("span", "sync-badge " + status[1], status[0]);
    actions.appendChild(badge);

    const detailLink = document.createElement("a");
    detailLink.className = "soft-button";
    detailLink.href = "/campaigns/" + encodeURIComponent(campaign.id);
    detailLink.textContent = "View details";
    actions.appendChild(detailLink);

    const syncButton = textElement("button", "soft-button", campaign.salesforce_campaign_id ? "Refresh Salesforce sync" : "Sync to Salesforce");
    syncButton.type = "button";
    syncButton.addEventListener("click", () => syncCampaign(campaign.id, syncButton));
    actions.appendChild(syncButton);

    if (isCalling) {
      const queueButton = textElement("button", "primary-action", "Open call queue");
      queueButton.type = "button";
      queueButton.addEventListener("click", () => openCallQueue(campaign.id));
      actions.appendChild(queueButton);
    } else {
      const sendButton = textElement("button", "primary-action", "➤ Send email");
      sendButton.type = "button";
      sendButton.addEventListener("click", () => openComposer(campaign.id));
      actions.appendChild(sendButton);
    }

    card.append(main, stats, actions);
    return card;
  }

  function statChip(label, value) {
    const chip = document.createElement("span");
    chip.className = "saved-stat";
    chip.append(textElement("small", "", label), textElement("strong", "", String(value)));
    return chip;
  }

  function cadenceButton(campaignId, action, label) {
    const button = textElement("button", "soft-button cadence-action", label);
    button.type = "button";
    button.addEventListener("click", async () => {
      button.disabled = true;
      const previous = button.textContent;
      button.textContent = "Updating…";
      try {
        const result = await api("/api/campaigns/" + encodeURIComponent(campaignId) + "/cadence", {
          method: "PATCH",
          body: JSON.stringify({action})
        });
        setMessage(result.message || "Cadence updated.");
        await loadCampaigns();
      } catch (error) {
        setMessage(error.message, true);
        button.disabled = false;
        button.textContent = previous;
      }
    });
    return button;
  }

  async function loadCampaigns() {
    list.innerHTML = '<div class="library-loading"><span class="loading-ring"></span> Loading saved campaigns…</div>';
    setMessage("");
    try {
      campaigns = await api("/api/campaigns?channel=" + channel);
      if (!Array.isArray(campaigns)) throw new Error("Campaign list response was not an array.");
      countLabel.textContent = campaigns.length + " saved campaign(s) · Maximum 50 contacts per batch";
      list.replaceChildren();
      if (!campaigns.length) {
        const empty = document.createElement("div");
        empty.className = "library-empty";
        empty.appendChild(textElement("span", "library-empty-icon", isCalling ? "☎" : "✉"));
        empty.appendChild(textElement("h3", "", isCalling ? "No saved calling campaigns yet" : "No saved email campaigns yet"));
        empty.appendChild(textElement("p", "", isCalling
          ? "Discover an audience, select contacts with a mobile number, run calling eligibility and save a calling campaign."
          : "Discover an audience, select up to 50 eligible contacts and save an email campaign to start personalised outreach."));
        const start = document.createElement("a");
        start.className = "primary-action";
        start.href = "/";
        start.textContent = "Start with contact discovery →";
        empty.appendChild(start);
        list.appendChild(empty);
        return;
      }
      campaigns.forEach((campaign) => list.appendChild(buildCampaignCard(campaign)));
    } catch (error) {
      list.replaceChildren(textElement("div", "library-empty error", error.message));
      setMessage(error.message, true);
    }
  }

  async function syncCampaign(campaignId, button) {
    button.disabled = true;
    const previous = button.textContent;
    button.textContent = "Syncing…";
    setMessage("");
    try {
      const result = await api("/api/campaigns/" + encodeURIComponent(campaignId) + "/sync-salesforce", {method: "POST"});
      setMessage("Salesforce Campaign sync completed. Campaign ID: " + (result.salesforce_campaign_id || "created"));
      await loadCampaigns();
    } catch (error) {
      setMessage(error.message, true);
      button.disabled = false;
      button.textContent = previous;
    }
  }

  // Email composer
  const overlay = $("composer-overlay");
  const recipientList = $("composer-recipient-list");

  function eligibleRecipients() {
    return (activeCampaign?.contacts || []).filter((contact) => !["ACCEPTED", "UNKNOWN", "SENDING", "SKIPPED"].includes(contact.email_status));
  }

  function contactStatus(contact) {
    if (contact.email_status === "ACCEPTED") return "Accepted";
    if (["UNKNOWN", "SENDING"].includes(contact.email_status)) return "Review Sent Items";
    if (contact.email_status === "FAILED") return "Failed · retryable";
    if (contact.email_status === "SKIPPED") return "Skipped";
    return "Not sent";
  }

  function renderRecipients() {
    if (!activeCampaign) return;
    const contacts = activeCampaign.contacts || [];
    const ready = eligibleRecipients().length;
    const accepted = contacts.filter((c) => c.email_status === "ACCEPTED").length;
    const uncertain = contacts.filter((c) => ["UNKNOWN", "SENDING"].includes(c.email_status)).length;
    $("composer-to-count").textContent = ready + " individual recipients ready";
    $("recipient-total").textContent = contacts.length + " / 50";
    $("recipient-ready").textContent = String(ready);
    $("recipient-accepted").textContent = String(accepted);
    $("recipient-uncertain").textContent = String(uncertain);
    $("composer-footer-status").textContent = ready + " individual email(s) ready · " + accepted + " already accepted";
    $("composer-send").disabled = ready === 0;
    recipientList.replaceChildren();
    contacts.forEach((contact) => {
      const row = document.createElement("div");
      row.className = "composer-recipient";
      const initial = (contact.first_name || contact.name || "C").slice(0, 1).toUpperCase();
      row.appendChild(textElement("span", "recipient-avatar", initial));
      const copy = document.createElement("div");
      copy.className = "recipient-copy";
      copy.appendChild(textElement("strong", "", [contact.first_name, contact.last_name].filter(Boolean).join(" ") || contact.name || "Unnamed contact"));
      copy.appendChild(textElement("small", "", contact.email || "No email address"));
      copy.appendChild(textElement("small", "recipient-company", [contact.account_name, contact.account_industry].filter(Boolean).join(" · ") || "Salesforce contact"));
      copy.appendChild(textElement("small", "recipient-status", contactStatus(contact)));
      row.appendChild(copy);
      recipientList.appendChild(row);
    });
    if (!contacts.length) recipientList.appendChild(textElement("div", "empty-block", "No saved recipients."));
    populatePreviewSelector();
  }

  function defaultEmailHtml() {
    return [
      "<p>Hi {{firstName}},</p>",
      "<p>I’m reaching out because teams in the <strong>{{industry}}</strong> sector are continually looking for practical ways to improve customer engagement and business development efforts.</p>",
      "<p>I thought it could be useful to connect and learn what your team at <strong>{{accountName}}</strong> is currently prioritising.</p>",
      "<p>Would you be open to a brief conversation next week?</p>",
      "<p>Best regards,<br>{{senderName}}</p>"
    ].join("\n");
  }

  function sanitizeComposerHtml(source) {
    const parsed = new DOMParser().parseFromString("<!doctype html><body>" + String(source || "") + "</body>", "text/html");
    const allowedTags = new Set(["p", "br", "strong", "b", "em", "i", "u", "ul", "ol", "li", "h1", "h2", "h3", "blockquote", "div", "span", "a", "img"]);
    const discardedTags = new Set(["script", "style", "iframe", "object", "embed", "svg", "math"]);
    const allowedProtocols = new Set(["http:", "https:", "mailto:", "cid:"]);

    function cleanChildren(parent) {
      [...parent.childNodes].forEach((node) => {
        if (node.nodeType === Node.TEXT_NODE) return;
        if (node.nodeType !== Node.ELEMENT_NODE) {
          node.remove();
          return;
        }

        const tag = node.tagName.toLowerCase();
        if (discardedTags.has(tag)) {
          node.remove();
          return;
        }
        cleanChildren(node);
        if (!allowedTags.has(tag)) {
          const fragment = document.createDocumentFragment();
          while (node.firstChild) fragment.appendChild(node.firstChild);
          node.replaceWith(fragment);
          return;
        }

        [...node.attributes].forEach((attribute) => {
          const name = attribute.name.toLowerCase();
          const allowed = tag === "a"
            ? ["href", "target", "rel"].includes(name)
            : tag === "img" ? ["src", "alt"].includes(name) : false;
          if (!allowed) {
            node.removeAttribute(attribute.name);
            return;
          }
          if (name === "href" || name === "src") {
            const value = attribute.value.trim();
            let protocol = "";
            try { protocol = new URL(value, window.location.href).protocol; } catch { /* invalid URL */ }
            const relative = value.startsWith("/") || value.startsWith("#");
            if (!relative && !allowedProtocols.has(protocol)) node.removeAttribute(attribute.name);
          }
          if (name === "target" && !["_blank", "_self"].includes(attribute.value.toLowerCase())) {
            node.removeAttribute(attribute.name);
          }
        });
        if (tag === "a" && node.getAttribute("target") === "_blank") {
          node.setAttribute("rel", "noopener noreferrer");
        }
      });
    }

    cleanChildren(parsed.body);
    return parsed.body.innerHTML;
  }

  function setComposerHtml(value) {
    const clean = sanitizeComposerHtml(value);
    $("composer-html").value = clean;
    const editor = $("composer-editor");
    if (editor) editor.innerHTML = clean;
  }

  function getComposerHtml() {
    const editor = $("composer-editor");
    const clean = sanitizeComposerHtml(editor ? editor.innerHTML : $("composer-html").value);
    $("composer-html").value = clean;
    return clean;
  }

  function syncComposerHtml() {
    const editor = $("composer-editor");
    if (editor) $("composer-html").value = editor.innerHTML;
  }

  function setComposerTab(tab) {
    activeTab = tab;
    document.querySelectorAll("[data-compose-tab]").forEach((button) => button.classList.toggle("active", button.dataset.composeTab === tab));
    $("composer-compose-view").hidden = tab !== "compose";
    $("composer-preview-view").hidden = tab !== "preview";
    if (tab === "preview") renderPreview();
  }

  function mergeTemplate(value, contact) {
    const tokens = {
      firstName: contact.first_name || (contact.name || "").split(" ")[0] || "",
      lastName: contact.last_name || (contact.name || "").split(" ").slice(1).join(" "),
      fullName: contact.name || [contact.first_name, contact.last_name].filter(Boolean).join(" "),
      email: contact.email || "",
      accountName: contact.account_name || "",
      industry: contact.account_industry || "",
      campaignName: activeCampaign?.campaign?.name || "",
      senderName: $("sender-name").dataset.sender || "Your account team",
    };
    return String(value || "").replace(/\{\{\s*([a-zA-Z]+)\s*\}\}/g, (_, key) => tokens[key] ?? "");
  }

  function populatePreviewSelector() {
    const select = $("composer-preview-contact");
    if (!select) return;
    const previous = select.value;
    select.replaceChildren();
    (activeCampaign?.contacts || []).forEach((contact) => {
      const option = document.createElement("option");
      option.value = contact.salesforce_contact_id;
      option.textContent = [contact.name, contact.email].filter(Boolean).join(" · ");
      select.appendChild(option);
    });
    if ([...select.options].some((option) => option.value === previous)) select.value = previous;
    renderPreview();
  }

  function renderPreview() {
    if (!activeCampaign) return;
    const id = $("composer-preview-contact").value;
    const contact = (activeCampaign.contacts || []).find((item) => item.salesforce_contact_id === id) || activeCampaign.contacts?.[0];
    if (!contact) return;
    const first = contact.first_name || (contact.name || "").split(" ")[0] || "there";
    $("preview-to").textContent = (contact.name || "Contact") + " <" + (contact.email || "") + ">";
    $("preview-subject").textContent = mergeTemplate($("composer-subject").value, contact);
    const body = mergeTemplate(getComposerHtml(), contact);
    $("composer-preview-frame").srcdoc = "<!doctype html><html><head><meta charset='utf-8'><style>body{font:14px/1.65 Arial,sans-serif;color:#25243a;padding:24px}img{max-width:100%}</style></head><body>" + body + "</body></html>";
  }

  async function checkSender() {
    $("sender-name").textContent = "Checking Outlook sender…";
    $("sender-help").textContent = "Verifying Power Automate connection.";
    $("sender-dot").className = "provider-dot checking";
    try {
      const result = await api("/api/integrations/outlook/status");
      if (result.connected) {
        $("sender-name").textContent = result.sender_email || "Outlook sender connected";
        $("sender-name").dataset.sender = result.display_name || result.sender_email || "";
        $("sender-help").textContent = "Power Automate is connected to this Outlook mailbox. Individual messages are sent from this account.";
        $("sender-dot").className = "provider-dot connected";
      } else {
        $("sender-name").textContent = "Outlook sender not detected";
        $("sender-help").textContent = result.error || "Set POWER_AUTOMATE_FLOW_URL and POWER_AUTOMATE_SHARED_SECRET in .env.";
        $("sender-dot").className = "provider-dot disconnected";
      }
    } catch (error) {
      $("sender-name").textContent = "Outlook sender not detected";
      $("sender-help").textContent = error.message;
      $("sender-dot").className = "provider-dot disconnected";
    }
  }

  async function openComposer(campaignId) {
    activeCampaignId = campaignId;
    activeCampaign = null;
    attachments = [];
    overlay.hidden = false;
    document.body.classList.add("modal-open");
    $("composer-title").textContent = "Loading campaign…";
    $("composer-notice").hidden = true;
    setComposerHtml(defaultEmailHtml());
    $("composer-subject").value = "An idea for {{accountName}}";
    $("composer-prompt").value = "";
    $("composer-cc").value = "";
    $("composer-bcc").value = "";
    $("composer-attachments").value = "";
    $("composer-attachment-names").textContent = "No attachments selected · 8 files / 2.8 MB combined";
    setComposerTab("compose");
    try {
      activeCampaign = await api("/api/campaigns/" + encodeURIComponent(campaignId));
      $("composer-title").textContent = activeCampaign.campaign.name;
      $("composer-subtitle").textContent = "One individual message per contact · " + activeCampaign.contacts.length + " saved recipients · Maximum 50 per batch";
      setComposerHtml(defaultEmailHtml());
      renderRecipients();
      await checkSender();
    } catch (error) {
      showComposerNotice(error.message, true);
    }
  }

  function showComposerNotice(text, error = false) {
    const node = $("composer-notice");
    node.textContent = text || "";
    node.hidden = !text;
    node.classList.toggle("error", error);
    node.classList.toggle("success", Boolean(text) && !error);
  }

  function closeComposer() {
    overlay.hidden = true;
    document.body.classList.remove("modal-open");
    activeCampaignId = null;
    activeCampaign = null;
  }

  async function generateDraft() {
    const button = $("generate-email-draft");
    button.disabled = true;
    button.textContent = "Generating…";
    try {
      const result = await api("/api/campaigns/" + encodeURIComponent(activeCampaignId) + "/draft", {
        method: "POST",
        body: JSON.stringify({prompt: $("composer-prompt").value})
      });
      $("composer-subject").value = result.subject || $("composer-subject").value;
      setComposerHtml(result.html || getComposerHtml());
      $("draft-help").textContent = result.source === "claude"
        ? "Draft generated with Claude using saved Salesforce Account industry context."
        : "Industry-aware starter draft loaded. Add ANTHROPIC_API_KEY to enable prompt-based Claude drafting.";
      showComposerNotice("Email draft prepared. Review the personalised preview before sending.");
      if (activeTab === "preview") renderPreview();
    } catch (error) {
      showComposerNotice(error.message, true);
    } finally {
      button.disabled = false;
      button.textContent = "✧ Draft / rewrite with AI";
    }
  }

  async function fileToAttachment(file) {
    const dataUrl = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => reject(new Error("Could not read " + file.name));
      reader.readAsDataURL(file);
    });
    return {name: file.name, contentType: file.type || "application/octet-stream", contentBytes: dataUrl.split(",")[1]};
  }

  async function sendEmails() {
    if (!activeCampaignId || !activeCampaign) return;
    const button = $("composer-send");
    button.disabled = true;
    button.textContent = "Sending…";
    showComposerNotice("");
    try {
      const files = [...($("composer-attachments").files || [])];
      if (files.length > 8) throw new Error("Choose no more than 8 attachments.");
      let total = files.reduce((sum, file) => sum + file.size, 0);
      if (total > 2800000) throw new Error("Combined attachment size must be below 2.8 MB.");
      const encoded = await Promise.all(files.map(fileToAttachment));
      const split = (value) => value.split(",").map((item) => item.trim()).filter(Boolean);
      const result = await api("/api/campaigns/" + encodeURIComponent(activeCampaignId) + "/send", {
        method: "POST",
        body: JSON.stringify({
          subject: $("composer-subject").value,
          html: getComposerHtml(),
          cc: split($("composer-cc").value),
          bcc: split($("composer-bcc").value),
          attachments: encoded
        })
      });
      showComposerNotice("Outlook accepted " + (result.accepted_count || 0) + " · Failed " + (result.failed_count || 0) + " · Uncertain " + (result.unknown_count || 0) + " · Remaining retryable " + (result.remaining_retryable_count || 0) + ". Each click processes up to 50 contacts. Salesforce Task logging is included in the send result.");
      activeCampaign = await api("/api/campaigns/" + encodeURIComponent(activeCampaignId));
      renderRecipients();
      await loadCampaigns();
    } catch (error) {
      showComposerNotice(error.message, true);
    } finally {
      button.disabled = eligibleRecipients().length === 0;
      button.textContent = "➤ Send personalised emails";
    }
  }

  async function saveCadence() {
    const weekdays = [...document.querySelectorAll("#cadence-weekdays input:checked")].map((input) => Number(input.value));
    const payload = {
      frequency: $("cadence-frequency").value,
      interval: Number($("cadence-interval").value || 1),
      days_of_week: weekdays,
      send_time: $("cadence-time").value,
      time_zone: $("cadence-time-zone").value || "Asia/Kolkata",
      start_date: $("cadence-start-date").value,
      max_runs: Number($("cadence-max-runs").value || 3),
      subject: $("composer-subject").value,
      html: getComposerHtml(),
      cc: $("composer-cc").value.split(",").map((x) => x.trim()).filter(Boolean),
      bcc: $("composer-bcc").value.split(",").map((x) => x.trim()).filter(Boolean),
      attachments: []
    };
    const cadenceFiles = [...($("composer-attachments").files || [])];
    const cadenceTotalBytes = cadenceFiles.reduce((sum, file) => sum + file.size, 0);
    if (cadenceFiles.length > 8 || cadenceTotalBytes > 2800000) {
      $("cadence-message").textContent = "Cadence attachments are limited to 8 files and 2.8 MB combined.";
      $("cadence-message").className = "composer-inline-message error";
      return;
    }
    payload.attachments = await Promise.all(cadenceFiles.map(fileToAttachment));
    const button = $("composer-save-cadence");
    button.disabled = true;
    button.textContent = "Saving…";
    try {
      const result = await api("/api/campaigns/" + encodeURIComponent(activeCampaignId) + "/cadence", {
        method: "POST", body: JSON.stringify(payload)
      });
      $("cadence-message").textContent = result.message || "Cadence saved.";
      showComposerNotice("Cadence saved. " + (result.message || ""));
      await loadCampaigns();
    } catch (error) {
      $("cadence-message").textContent = error.message;
      $("cadence-message").className = "composer-inline-message error";
    } finally {
      button.disabled = false;
      button.textContent = "Save cadence";
    }
  }

  // Calling queue
  const queueOverlay = $("calling-queue-overlay");
  async function openCallQueue(campaignId) {
    activeCampaignId = campaignId;
    queueOverlay.hidden = false;
    document.body.classList.add("modal-open");
    $("calling-queue-title").textContent = "Loading calling queue…";
    $("queue-contacts").replaceChildren();
    $("queue-summary").replaceChildren();
    $("queue-message").textContent = "";
    try {
      const data = await api("/api/campaigns/" + encodeURIComponent(campaignId));
      activeCampaign = data;
      const c = data.campaign;
      $("calling-queue-title").textContent = c.name;
      $("calling-queue-subtitle").textContent = "Saved audience · " + data.contacts.length + " contacts · " + (c.lookback_days || 90) + "-day activity window";
      const cards = [
        ["Saved contacts", data.contacts.length],
        ["Ready", data.contacts.filter((x) => ["NOT_STARTED", "FAILED"].includes(x.call_status)).length],
        ["Completed", c.call_completed_count || 0],
        ["Failed", c.call_failed_count || 0]
      ];
      cards.forEach(([label, value]) => {
        const card = document.createElement("div");
        card.className = "queue-stat";
        card.append(textElement("small", "", label), textElement("strong", "", String(value)));
        $("queue-summary").appendChild(card);
      });
      $("queue-contacts").replaceChildren();
      data.contacts.forEach((contact) => {
        const row = document.createElement("tr");
        [contact.name, contact.account_name || "—", contact.mobile_phone || "—", contact.call_status || "NOT_STARTED", contact.call_result || contact.last_error || "—"].forEach((value) => {
          const cell = document.createElement("td");
          cell.textContent = value ?? "—";
          row.appendChild(cell);
        });
        $("queue-contacts").appendChild(row);
      });
    } catch (error) {
      $("queue-message").textContent = error.message;
      $("queue-message").className = "composer-inline-message error";
    }
  }

  async function exportOrum() {
    if (!activeCampaignId) return;
    const button = $("queue-export");
    button.disabled = true;
    button.textContent = "Checking eligibility…";
    try {
      const response = await fetch("/api/campaigns/" + encodeURIComponent(activeCampaignId) + "/orum.csv", {cache: "no-store"});
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        const detail = data.detail || data.message || "Orum export failed.";
        throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "campaign-manager-orum.csv";
      link.click();
      URL.revokeObjectURL(url);
      $("queue-message").textContent = "Eligible contacts exported. Import the CSV into Orum, then disposition webhooks will update this campaign.";
      $("queue-message").className = "composer-inline-message success";
    } catch (error) {
      $("queue-message").textContent = error.message;
      $("queue-message").className = "composer-inline-message error";
    } finally {
      button.disabled = false;
      button.textContent = "↓ Export eligible contacts to Orum";
    }
  }

  $("library-refresh")?.addEventListener("click", loadCampaigns);
  $("composer-close")?.addEventListener("click", closeComposer);
  $("composer-cancel")?.addEventListener("click", closeComposer);
  overlay?.addEventListener("mousedown", (event) => { if (event.target === overlay) closeComposer(); });
  $("refresh-sender")?.addEventListener("click", checkSender);
  $("generate-email-draft")?.addEventListener("click", generateDraft);
  $("composer-send")?.addEventListener("click", sendEmails);
  $("composer-preview-contact")?.addEventListener("change", renderPreview);
  $("composer-subject")?.addEventListener("input", () => { if (activeTab === "preview") renderPreview(); });
  $("composer-editor")?.addEventListener("input", () => { syncComposerHtml(); if (activeTab === "preview") renderPreview(); });
  $("composer-open-cadence")?.addEventListener("click", () => { $("composer-cadence-panel").hidden = !$("composer-cadence-panel").hidden; });
  $("composer-save-cadence")?.addEventListener("click", saveCadence);
  $("composer-attachments")?.addEventListener("change", () => {
    attachments = [...$("composer-attachments").files];
    $("composer-attachment-names").textContent = attachments.length
      ? attachments.map((file) => file.name).join(" · ")
      : "No attachments selected · 8 files / 2.8 MB combined";
  });
  document.querySelectorAll("[data-compose-tab]").forEach((button) => button.addEventListener("click", () => setComposerTab(button.dataset.composeTab)));
  const emailToolbar = document.querySelector(".email-editor-toolbar");
  emailToolbar?.querySelectorAll("button").forEach((button) => {
    button.addEventListener("mousedown", (event) => event.preventDefault());
  });
  document.querySelectorAll("[data-editor-command]").forEach((button) => button.addEventListener("click", () => {
    const editor = $("composer-editor");
    editor?.focus();
    if (!editor) return;
    document.execCommand(button.dataset.editorCommand, false, null);
    syncComposerHtml();
    if (activeTab === "preview") renderPreview();
  }));
  $("composer-insert-link")?.addEventListener("click", () => {
    const editor = $("composer-editor");
    if (!editor) return;
    const url = window.prompt("Enter the link URL (https:// or mailto:)");
    if (!url) return;
    let parsed;
    try { parsed = new URL(url.trim()); } catch { showComposerNotice("Enter a complete valid link URL.", true); return; }
    if (!["http:", "https:", "mailto:"].includes(parsed.protocol)) {
      showComposerNotice("Only web links and mailto links are allowed.", true);
      return;
    }
    editor.focus();
    document.execCommand("createLink", false, parsed.href);
    const selection = window.getSelection();
    const anchorNode = selection?.anchorNode;
    const anchor = anchorNode?.nodeType === Node.ELEMENT_NODE
      ? anchorNode.closest("a")
      : anchorNode?.parentElement?.closest("a");
    if (anchor) {
      anchor.setAttribute("target", "_blank");
      anchor.setAttribute("rel", "noopener noreferrer");
    }
    syncComposerHtml();
    if (activeTab === "preview") renderPreview();
  });
  $("calling-queue-close")?.addEventListener("click", () => { queueOverlay.hidden = true; document.body.classList.remove("modal-open"); });
  $("queue-close-bottom")?.addEventListener("click", () => { queueOverlay.hidden = true; document.body.classList.remove("modal-open"); });
  queueOverlay?.addEventListener("mousedown", (event) => { if (event.target === queueOverlay) { queueOverlay.hidden = true; document.body.classList.remove("modal-open"); } });
  $("queue-export")?.addEventListener("click", exportOrum);

  if ($("cadence-start-date")) {
    const now = new Date();
    $("cadence-start-date").value = new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
    $("cadence-time-zone").value = Intl.DateTimeFormat().resolvedOptions().timeZone || "Asia/Kolkata";
  }

  loadCampaigns();

  const params = new URLSearchParams(window.location.search);
  const composeId = params.get("compose");
  const queueId = params.get("queue");
  if (composeId && channel === "EMAIL") {
    openComposer(composeId);
    params.delete("compose");
    window.history.replaceState({}, "", window.location.pathname + (params.toString() ? "?" + params.toString() : ""));
  }
  if (queueId && channel === "CALL") {
    openCallQueue(queueId);
    params.delete("queue");
    window.history.replaceState({}, "", window.location.pathname + (params.toString() ? "?" + params.toString() : ""));
  }
})();
