"use strict";

const $ = id => document.getElementById(id);
let snapshot, selected, pending = false;
const esc = text => String(text).replace(/[&<>"']/g, c => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
}[c]));

async function request(action, data = {}) {
    if (pending) return;
    pending = true;
    $("error").textContent = "";
    $("content").setAttribute("aria-busy", "true");
    try {
        const response = await fetch(action ? "api/action" : "api/state", action ? {
            method: "POST", headers: {"Content-Type":"application/json"},
            body: JSON.stringify({action, data, version: snapshot.version})
        } : {});
        if (!response.ok) {
            const {detail} = await response.json();
            if (response.status === 409) {
                const current = await fetch("api/state");
                if (current.ok) render(await current.json());
            }
            throw new Error(detail || "Check the route and try again.");
        }
        if (action === "__reset__") selected = null;
        render(await response.json());
    } catch (error) {
        if (!snapshot) $("content").textContent = "Routes unavailable";
        $("error").textContent = error.message + " Reload to check the latest dispatch.";
    } finally {
        pending = false;
        $("content").removeAttribute("aria-busy");
    }
}

function showPlan(quote) {
    const {state:s, report:r} = snapshot;
    const planning = s.stage === "plan";
    const west = quote?.id === "peninsula";
    const route = quote ? [west ? "west" : "east", "bridge"] : ["west", "east"];
    const use = (id, width, stroke, dash) =>
        `<use href="#route-${id}" stroke="${stroke}" stroke-width="${width}" stroke-dasharray="${dash}"/>`;
    $("traces").innerHTML = route.map((id, i) => {
        const complete = s.delivered.length > i;
        const obstructed = r.incident && s.delivered.length === i;
        const detour = r.events.some(e => e.leg === i && e.mode === "detour");
        const line = detour ? id+"-alt" : id;
        const color = !quote || obstructed ? "#ffc47a" : detour ? "#9cc8ff" : "#65ecdb";
        const dash = complete ? "none" : !quote ? "2 15" : "12 11";
        const bypass = obstructed ? use(id+"-alt", 5, "#9cc8ff", "6 6") : "";
        return use(line, 12, "#03162899", "none") + use(line, 5, color, dash) + bypass;
    }).join("");
    for (const id of ["H11", "H12"]) {
        const done = s.delivered.includes(id);
        const eta = quote?.stops.find(t => t.id === id).eta;
        $(id.toLowerCase()).classList.toggle("done", done);
        $("t"+id.slice(1)).textContent = id + " · " + (done ? "Done" : eta || "At risk");
    }
    $("depot").textContent = planning ? `${s.free} available` :
        s.stage === "reserved" ? "2 reserved" : "2 sent";
    $("mapkey").textContent = !quote ? (s.free ? "No viable route" : "Stock unavailable") :
        r.incident ? "Amber hold · Blue detour" :
        s.stage === "complete" ? "Both stops delivered" : quote.title + (planning ? " preview" : " · SJ-247");
    $("mapkey").className = "key" + (!quote || r.incident ? " blocked" : s.stage === "complete" ? " solid" : "");
    $("routeDesc").textContent = !quote ? "No available transfer to San Francisco and Oakland." :
        "From San Jose to " + quote.stops.map(t => t.city + " by " + t.eta).join(", then ") + " Pacific time.";
}

const money = n => "$" + n.toLocaleString("en-US");
const timeNote = mins => mins < 0 ? `${-mins} min late` : mins ? `${mins} min spare` : "At deadline";

function conditions(s, r) {
    const profile = r.profiles.find(p => p.id === r.profile);
    if (s.stage !== "plan") {
        const stops = r.forecast.stops;
        return `<div class="watch">
          <div class="legend"><b>${profile.name}</b><span>${r.dwell} min extra dwell</span></div>
          <ol class="progress">${[{id:"San Jose",eta:"Depot"},...stops].map((t,i) => {
            const done = i === 0 ? s.stage !== "reserved" : s.delivered.includes(t.id);
            return `<li class="${done ? "done" : t.penalty ? "delayed" : ""}"><b>${t.id}</b>
                <small>${i ? (done ? "Delivered " : "ETA ") + t.eta : done ? "Departed" : "Reserved"}</small></li>`;
          }).join("")}</ol>
        </div>`;
    }
    return `<div class="legend"><label for="traffic">Road conditions</label>
       <select id="traffic">${r.profiles.map(p => `<option value="${p.id}" ${p.id === r.profile ? "selected" : ""}>${p.name}</option>`).join("")}</select>
       </div>
       <div class="dwell"><label for="dwell">First stop dwell</label>
         <input type="range" min="0" max="90" step="5" id="dwell" value="${r.dwell}">
         <output for="dwell" id="minutes">+${r.dwell} min</output>
       </div>
       <p class="traffic-note">${profile.detail}</p>`;
}

function holdButton(r, cost, action, label) {
    if (r.permit?.approved || cost <= r.limit)
        return `<button class="dispatch" id="commit" data-action="${action}">${label}</button>`;
    return `<button class="dispatch" id="commit" data-action="${r.permit ? "authorize" : "review"}">
        ${r.permit ? "Simulate supervisor approval" : "Request approval for " + money(cost)}</button>`;
}

function planningPanel(s, r) {
    const blocked = !r.recommended;
    const chosen = r.quotes.find(q => q.id === selected && q.eligible);
    const choices = r.quotes.map(q => `
      <label class="option ${q.late ? "late" : ""}">
        <input type="radio" name="route" value="${q.id}"
          ${q.id === chosen?.id ? "checked" : ""} ${q.eligible ? "" : "disabled"}>
        <span><strong>${q.title}</strong>
          <small>${q.eta} PT · ${timeNote(q.slack)}${q.late ? " · " + money(q.penalty) + " penalty" : ""}</small>
        </span><b>${money(q.cost)}${q.surge ? `<small>+${money(q.surge)} fee</small>` : ""}</b>
      </label>`).join("");
    const advice = blocked ? "On hold" : r.recommended === chosen?.id ? "Lowest on-time fare" : "Earlier arrival";
    const review = chosen && chosen.cost > r.limit;
    return `
      <p>${!s.free ? "Both spares are allocated elsewhere. Release the hold or escalate the shortage."
        : blocked ? "All carriers miss noon. Reduce dock dwell, change road conditions or escalate to the buyer."
        : "Two machines will arrive at 14:10. Move spare units from San Jose to hotels 11 and 12 before noon."}</p>
      <div class="depot">
        <svg class="icon"><use href="#warehouse"/></svg>
        <div><strong>San Jose depot</strong><span>${s.free} units available</span></div>
        <button data-action="${!s.free ? "release" : "allocate"}">${!s.free ? "Release test hold" : "Allocate elsewhere"}</button>
      </div>
      <div class="summary"><h2>Freight options</h2><span>${advice}</span></div>
      <fieldset aria-label="Freight options">${choices}</fieldset>
      ${chosen ? `<div class="breakdown">Stop order <b>${chosen.stops.map(t => t.id + " " + t.eta).join(" → ")}</b></div>
          ${review ? `<div class="notice">${r.permit?.approved ? "Supervisor approved this fare." : "Freight exceeds the $300 planner limit by " + money(chosen.cost - r.limit) + "."}
              ${r.permit && !r.permit.approved ? " Awaiting local supervisor review." : ""}</div>` : ""}
          ${holdButton(r, chosen.cost, "reserve", "Reserve 2 units for " + money(chosen.cost))}` :
        `<button class="dispatch" data-action="escalate" ${s.escalated ? "disabled" : ""}>${s.escalated ? "In buyer queue" : "Escalate to buyer"}</button>`}`;
}

function incidentPanel(r) {
    const [wait, detour] = r.options;
    const savings = wait.total - detour.total;
    return `<section class="obstruction">
      <h2>${r.issue}</h2>
      <p>${r.in_transfer} ${r.in_transfer === 1 ? "stop remains" : "stops remain"}. The map shows arrival times if you wait. Blue marks the diversion.</p>
      <div class="alternatives">${r.options.map(o => `
         <div class="alternative">
            <strong>${o.title}</strong>
            <small>+${o.minutes} min · ${o.forecast.eta} PT</small>
            <span>Freight ${money(o.forecast.cost)}</span>
            <span>Delay ${money(o.forecast.penalty)}</span>
            <b>${money(o.total)} total</b>
         </div>`).join("")}</div>
      <p>${savings > 0 ? "Diverting saves " + money(savings) : savings < 0 ? "Waiting saves " + money(-savings) : "Both options cost the same"} including projected delay charges.</p>
      ${detour.forecast.cost > r.limit ? `<div class="notice">${r.permit?.approved ? "Overage approved." : "Diversion exceeds the $300 freight limit."}</div>` : ""}
      ${holdButton(r,detour.forecast.cost,"detour","Take " + detour.title + " for +" + money(detour.fee))}
      <button class="secondary" data-action="wait">Wait for clearance</button>
    </section>`;
}

function transferPanel(s, r) {
    const complete = s.stage === "complete";
    const reserved = s.stage === "reserved";
    const message = complete ? "Both deliveries recorded. Review the charges and download the transfer manifest." :
        reserved ? "Both machines are reserved. Release the van or cancel before departure to replan." :
        `Confirm delivery at ${r.next} or report an obstruction on the next leg.`;
    if (r.incident) return incidentPanel(r);
    return `
      <p>${message}</p>
      <div class="summary"><h2>${r.active.title}</h2>
        <span>${complete ? "Closed" : reserved ? "Reserved" : "In transit"}</span></div>
      ${r.active.stops.map(t => `<div class="trip">
        <div><b>${t.id}</b><span><strong>${t.city}</strong><small>${s.delivered.includes(t.id) ? "Delivered" : "Expected"} ${t.eta} PT</small></span></div>
        <span class="${t.penalty ? "warn" : ""}">${timeNote(t.slack)}</span>
      </div>`).join("")}
      <div class="breakdown">Base freight <b>${money(r.active.base)}</b></div>
      ${r.active.surge ? `<div class="breakdown">Traffic surcharge <b>${money(r.active.surge)}</b></div>` : ""}
      ${r.events.map(e => `<div class="breakdown">${e.title} (+${e.minutes} min)<b>${money(e.fee)}</b></div>`).join("")}
      <div class="breakdown">Accrued delay charges <b>${money(r.accrued)}</b></div>
      ${r.exposure ? `<div class="breakdown">Projected delay <b class="warn">${money(r.exposure)}</b></div>` : ""}
      <div class="breakdown total">${complete ? "Final cost" : "Projected cost"} <b>${money(r.freight+r.accrued+r.exposure)}</b></div>
      <button class="dispatch" data-action="${complete ? "manifest" : reserved ? "dispatch" : "deliver"}">
        ${complete ? "Download manifest" : reserved ? "Dispatch van" : "Confirm " + r.next + " delivery"}
      </button>
      ${reserved ? '<button class="secondary" data-action="cancel">Cancel reservation</button>' : ""}
      ${r.issue ? '<button class="secondary" data-action="incident">Report road incident</button>' : ""}
      ${complete ? '<button class="secondary" data-action="log">Review dispatch activity</button>' : ""}`;
}

function display(s,r) {
    if (!r.quotes.some(q => q.id === selected && q.eligible)) selected = r.recommended;
    $("reference").textContent = r.transfer ? "Transfer " + r.transfer : "Order MO-247";
    const covered = r.covered === 12;
    $("content").innerHTML = `
      <div class="units" aria-hidden="true">
       ${Array.from({length:12}, (_,i) => `<i class="${i < r.covered ? "" : "uncovered"}"></i>`).join("")}
      </div>
      <div class="stats ${covered ? "covered" : ""}">
        <span>${r.covered} hotels on track</span>
        <span>${covered ? s.delivered.length+" of 2 delivered" : (12-r.covered)+(s.stage==="complete" ? " late" : " at risk")}</span>
      </div>
      ${s.stage === "plan" ? planningPanel(s,r) : transferPanel(s,r)}`;
    showPlan(r.forecast || r.quotes.find(q => q.id === selected));
}

function render(result) {
    snapshot = result;
    $("trafficDesk").innerHTML = conditions(result.state,result.report);
    display(result.state, result.report);
}

function manifest() {
    const {report:r,state:s} = snapshot;
    if (s.stage !== "complete") return;
    const rows = [["Transfer","Route","Hotel","City","Delivery PT","Delay charge USD"],
        ...r.active.stops.map(t => [r.transfer,r.active.title,t.id,t.city,t.eta,t.penalty]),
        [],["Base freight",r.active.base],["Traffic surcharge",r.active.surge],
        ...r.events.map(e => [e.title, e.fee]),["Total delay", r.accrued],["Total USD",r.freight+r.accrued]];
    const file = new Blob([rows.map(row => row.join(",")).join("\r\n")], {type:"text/csv"});
    const a = document.createElement("a");
    a.download = "SJ-247-deliveries.csv";
    a.href = URL.createObjectURL(file);
    a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href), 1000);
}

function activity() {
    const events = snapshot?.history || [];
    $("events").innerHTML = events.length ? [...events].reverse().map(e => `
        <li><time>${esc(new Date(e.at).toLocaleString("en-US",{timeZone:"America/Los_Angeles",timeZoneName:"short"}))}</time>${esc(e.summary)}</li>`
    ).join("") : "<li>No activity recorded yet.</li>";
    $("log").showModal();
}

$("activity").onclick = activity;
$("startOver").onclick = () => {
    if (!snapshot) return request();
    $("confirm").returnValue = "";
    $("confirm").showModal();
};
$("confirm").onclose = () => {
    if ($("confirm").returnValue === "yes") request("__reset__");
};
$("content").onchange = e => {
    if (e.target.name !== "route") return;
    selected = e.target.value;
    display(snapshot.state, snapshot.report);
    $("content").querySelector("input:checked")?.focus({preventScroll:true});
};

$("trafficDesk").oninput = e => {
    if (e.target.id !== "dwell" || pending) return;
    const dwell = +e.target.value;
    const r = snapshot.report;
    const preview = r.preview.find(p => p.minutes === dwell);
    if (!preview) return;
    $("minutes").textContent = "+" + dwell + " min";
    selected = preview.recommended;
    display(snapshot.state, {...r, ...preview, permit: dwell === r.dwell ? r.permit : null});
};
$("trafficDesk").onchange = async e => {
    const id = e.target.id;
    if (pending || !["traffic", "dwell"].includes(id)) return;
    const profile = $("traffic").value;
    const dwell = +$("dwell").value;
    if (profile === snapshot.report.profile && dwell === snapshot.report.dwell) return;
    selected = null;
    await request("conditions", {profile, dwell});
    render(snapshot);
    $(id)?.focus({preventScroll:true});
};
$("content").onclick = async e => {
    const action = e.target.closest("button")?.dataset.action;
    if (!action || pending) return;
    if (action === "log") return activity();
    if (action === "manifest") return manifest();
    const {transfer, next} = snapshot.report;
    const cmd = ["detour","wait"].includes(action) ? "resolve" : action;
    await request(cmd, {route:selected, transfer, stop:next, mode:action});
    const target = $("content").querySelector("button.dispatch:not(:disabled)") ||
        $("content").querySelector("button");
    if (target) target.focus({preventScroll:true});
};
request();
