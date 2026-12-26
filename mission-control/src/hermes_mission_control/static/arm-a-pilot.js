(() => {
  const root = document.getElementById("paper-pilot");
  if (!root) return;
  const el = id => document.getElementById("paper-" + id);
  const button = key => root.querySelector('[data-pilot="' + key + '"]');
  let current, sequence = 0, busy = false;
  function render(s) {
    current = s;
    const h = s.health, fresh = s.online, age = s.now_ms - h.quote_ms;
    const stopped = s.action === "stop" || !!h.halt;
    const expired = s.now_ms >= Date.parse(s.end);
    const status = value => ({ timeout:"Decision timed out", capacity:"Subscription unavailable",
      exhausted:"Call budget exhausted", mandate_expired:"Mandate expired",
      expired:"Decision window elapsed", observation_invalidated:"Observation invalidated" }[value] || value);
    const exhausted = s.calls >= s.limit && !["calling","revalidating"].includes(h.decision);
    const label = expired ? "Mandate expired" : !fresh ? "VM1 offline" : h.revision !== s.revision ? "Awaiting VM1" :
      stopped ? "Stopped" : !s.active ? "Outside window" :
      s.action === "pause" ? "Paused" : h.fault ? "Degraded" :
      exhausted ? "Call budget exhausted" :
      age >= 0 && age <= 5000 && h.watchdog && h.journal ? "Running" : "Waiting for health";
    el("name").textContent = s.identity + " · " + s.symbol;
    el("state").textContent = [label, "Requested " + s.action, h.halt || h.fault,
      expired && exhausted ? "Call budget exhausted" : "", expired ? "Expired " + new Date(s.end).toISOString().slice(11,16) + " UTC" : "Expires " + new Date(s.end).toISOString().slice(11,16) + " UTC"].filter(Boolean).join(" · ");
    el("health").replaceChildren(...[
      ["VPS1 quote", age >= 0 && age <= 5000 ? age + " ms" : "Stale"],
      ["Watchdog", h.watchdog ? "Active" : "Missing"],
      ["Codex", expired ? "Mandate expired" : !h.capacity ? "Subscription unavailable" : exhausted ? "Call budget exhausted" : status(h.decision)],
      ["VM2 journal", h.journal ? "Synced" : h.pending + " pending"]
    ].map(([key, value]) => {
      const cell = document.createElement("div"), text = document.createElement("strong");
      cell.className = "metric";
      text.textContent = fresh ? value : "Unknown";
      cell.append(key, document.createElement("br"), text);
      return cell;
    }));
    el("account").textContent = s.model + " · " + s.calls + "/" + s.limit +
      " wakes · Last decision " + (status(s.outcome) || "none") +
      (fresh ? " · Position " + h.quantity + " · Realized net " + h.net + " USDT" : "");
    button("start").disabled = busy || stopped || !fresh || !s.active || !h.watchdog ||
      !h.journal || s.action === "start" || s.calls >= s.limit;
    button("pause").disabled = busy || stopped || s.action !== "start";
    button("stop").disabled = s.action === "stop";
  }
  async function update(action) {
    if (action && !current) return;
    if (!action && busy) return;
    if (action === "start" && !window.confirm("Start subscription-backed paper decisions for " + current.identity + "?")) return;
    const id = ++sequence;
    if (action) { busy = true; render(current); el("message").textContent = "Sending command…"; }
    try {
      const res = await fetch("/api/arm-a/" + (action ? "command" : "status"), {
        cache: "no-store", signal: AbortSignal.timeout(5000),
        ...(action ? {method:"POST", headers:{"Content-Type":"application/json","X-Hermes-Intent":"founder-action"},
          body:JSON.stringify({action, revision:current.revision, mandate:current.mandate})} : {})
      });
      const data = await res.json();
      if (!res.ok || data.mode !== "paper_only") throw new Error(data.detail || "Invalid status");
      if (sequence !== id) return;
      busy = false;
      render(data);
      if (action) el("message").textContent = "VM2 recorded " + action + ". Check VM1 acknowledgement above.";
    } catch (error) {
      if (sequence !== id) return;
      busy = false;
      button("start").disabled = true;
      el("state").textContent = "Health unavailable. No command acknowledgement assumed.";
      el("health").replaceChildren();
      el("account").textContent = "";
      if (action) el("message").textContent = "Command unconfirmed. " + error.message;
    }
  }
  root.querySelectorAll("[data-pilot]").forEach(b => b.onclick = () => update(b.dataset.pilot));
  el("refresh").onclick = () => update();
  update();
  setInterval(() => { if (!document.hidden) update(); }, 3000);
})();
