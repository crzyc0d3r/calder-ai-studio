/* The committee reviews the same persisted bid as the proposal editor. */
function renderStrategy({model,section,select,changeSection,submit,escape,open,reset,log}) {
  const $ = id => document.getElementById(id);
  const s = model.report.strategy;
  const paper = $("business");
  const money = n => n.toLocaleString("en-US",{style:"currency",currency:"USD",maximumFractionDigits:0});
  const pct = n => (100*n).toFixed(1)+"%";
  const room = s.remaining <= 0 ? "Closed" : s.remaining+"h left";
  const decision = s.released ? "Ready to export" : s.recommendation === "Bid" ? "Lead approval" : s.recommendation;
  $("deadline").textContent = "Due " + s.due + " PT";
  $("decisionChip").textContent = decision + "  ·  " + s.score + "/100";
  $("decisionChip").className = s.released ? "open" : "held";
  document.querySelectorAll("#sections button[data-section]").forEach(button => {
    button.setAttribute("aria-pressed",String(button.dataset.section === section));
  });
  if (section === "proposal") { paper.replaceChildren(); return; }

  const button = (label,action,style="ghost") => '<button class="' + style + '" data-do="' + action + '">' + label + '</button>';
  const heading = (title,description) => `
    <div class="businessHead"><div><h1>${title}</h1><p>${description}</p></div>
    <div class="controls">${button("Review history","history")}${button("Reset demo","reset")}</div></div>`;

  function owners() {
    return `<section class="sheet"><h2>Owner queue</h2><p>Reviewers work in parallel. Allow two hours per open response and four hours for production.</p>
    ${s.owners.map(person => `<div class="ownerLine"><span class="monogram">${person.name.split(" ").map(n=>n[0]).join("")}</span>
      <div><strong>${person.name}</strong><small>${person.count-person.pending.length} of ${person.count} reviewed</small></div>
      <div class="controls">${person.pending.length ? person.pending.map(id=>button("§"+id,"row:"+id,"attach")).join("") : '<span class="check">Clear</span>'}</div></div>`).join("")}
      <div class="ownerLine summary"><b>Time needed</b><b>${s.runway}h</b></div>
    </section>`;
  }

  function lead() {
    const r = s.ruling;
    return `<section class="sheet"><h2>Committee decision</h2>
      ${r ? `<div class="signatureNote"><strong>${r.decision === "bid" ? "Bid authorized" : "No bid"}</strong>
          <p>${escape(r.note)}</p><small>${r.lead}, ${r.at} PT</small></div>` :
        `<p>${s.needs_lead ? "A change requires a fresh decision. Authorize release after clearing all blockers." :
          "The standard plan can proceed once all checks pass. A custom estimate or revised terms require lead approval."}</p>`}
      ${s.issues.length ? '<ul class="blockers">' + s.issues.map(issue=>'<li>'+escape(issue)+'</li>').join("") + '</ul>' : ""}
      <div class="controls">${s.issues.length ? "" : button("Authorize bid","bid","primary")}
      ${button("Record no bid","decline")}${button("Review terms","terms")}</div>
    </section>`;
  }

  function scorecard() {
    return `<section class="sheet scorecard"><div class="scoreHeader">
      <div class="dial"><svg viewBox="0 0 140 140" aria-hidden="true"><circle cx="70" cy="70" r="60" fill="none" stroke="#77417c" stroke-width="10"/>
        <circle cx="70" cy="70" r="60" pathLength="100" fill="none" stroke="#ffbfdd" stroke-width="10" stroke-dasharray="${s.score} 100" transform="rotate(-90 70 70)"/>
        <path d="M3 48l18 6" stroke="white" stroke-width="3"/></svg>
        <strong>${s.score}<small>/100</small></strong></div>
      <div><h2>${decision}</h2><p>${s.released ? "The proposal has cleared all release checks." : s.ruling?.decision==="decline" ? "Committee decision recorded." : escape(s.issues[0] || "Committee sign-off required.")}</p></div></div>
      ${s.scores.map(([name,value,max]) => `<div class="scoreline"><span>${name}</span><div><i style="width:${100*value/max}%"></i></div><b>${value} / ${max}</b></div>`).join("")}
      <details><summary>How we score bids</summary>
      <p>Site coverage earns up to 35 points, approved responses up to 25, each whole margin percentage point up to 25 and each spare hour up to 15. The threshold is 80. Missing evidence, unreviewed answers, margin below 12% or insufficient time still block release.</p></details>
    </section>`;
  }

  function economics() {
    return `<section class="sheet"><h2>Installation economics</h2>
      <p>Twelve hotels at $1,200 each. The plan includes ${s.hours} crew hours and a $440 reserve for two partner sites.</p>
      <div class="estimate" id="previewCosts"></div>
      <form id="estimateForm">
        <div class="costInputs">${[["labor","Crew $/hour",40,180],["freight","Freight $/site",50,500],["reserve","Reserve $",0,5000]]
          .map(([key,label,min,max])=>`<label>${label}<input name="${key}" type="number" step="1" min="${min}" max="${max}" value="${s[key]}" required></label>`).join("")}</div>
        <div class="controls"><button class="primary" id="applyBudget" type="submit">Apply estimate</button>
        <button type="button" id="stress">Model overtime</button><button type="reset">Revert</button></div>
      </form>
      <small>Preview only until applied. An applied estimate requires committee review.</small>
    </section>`;
  }

  function bindEstimate() {
    const form = $("estimateForm");
    const read = () => Object.fromEntries([...new FormData(form)].map(([k,v])=>[k,Number(v)]));
    const preview = () => {
      const data = read();
      const valid = form.checkValidity();
      $("applyBudget").disabled = !valid || Object.keys(data).every(key => data[key]===s[key]);
      if (!valid) {
        $("previewCosts").textContent = "Enter whole-dollar amounts within the input limits.";
        return;
      }
      const costs = [data.labor*s.hours, data.freight*12, 440, data.reserve];
      const total = costs.reduce((sum,n)=>sum+n,0), profit = s.revenue-total;
      const margin = profit/s.revenue, max = Math.max(s.revenue,total);
      $("previewCosts").innerHTML = `<div class="estimateTop"><b>${money(profit)} gross profit</b>
        <strong class="${margin<.12?"wait":"check"}">${pct(margin)} margin</strong></div>
        <div class="costBar" aria-hidden="true">${costs.map(c=>'<i style="width:'+100*c/max+'%"></i>').join("")}
        <span style="left:${88*s.revenue/max}%"></span></div>
        <small>${money(total)} cost on ${money(s.revenue)} revenue. The marker is the 12% margin floor.</small>
        <div class="legend">${costs.map((c,i)=>'<span><i></i>'+s.costs[i][0]+' <b>'+money(c)+'</b></span>').join("")}</div>
        ${profit!==s.profit ? '<p class="variance">'+money(Math.abs(profit-s.profit))+(profit<s.profit?" lower":" higher")+" profit than the active plan.</p>" : ""}`;
    };
    form.oninput = preview;
    form.onreset = () => queueMicrotask(preview);
    $("stress").onclick = () => {
      form.elements.labor.value = Math.min(180,Math.round(s.labor*1.5));
      form.elements.freight.value = Math.min(500,s.freight+50);
      preview();
    };
    form.onsubmit = e => {e.preventDefault(); submit("budget",read());};
    preview();
  }

  function amendments() {
    const rev = s.revision;
    const active = rev === "adopted";
    const disputed = rev === "pending";
    const progress = Math.min(100,100*s.elapsed/(s.elapsed+s.remaining));
    const workshop = model.report.rows.find(row=>row.id==="4.3");
    return `<div class="gridMain">
      <div class="stack"><section class="sheet changeSheet">
        <div class="changeTitle"><h2>Client bulletin 02</h2><span>${rev==="original" ? "Available to import" : s.version}</span></div>
        <p>Meridian procurement issued a shorter response period and a longer staff workshop. Compare the two versions before committing.</p>
        <div class="redline">
          <strong>§1.2 &nbsp; Submission deadline</strong>
          <p>Proposals must arrive by 17:00 PT on <del>June 12</del> <ins>June 10</ins>, 2026.</p>
          <strong>§4.3 &nbsp; Staff training</strong>
          <p>Each hotel must receive <del>60 minutes</del> <ins>90 minutes</ins> of training before handover. Record attendance.</p>
        </div>
        <div class="deltaRow"><span>48 fewer hours to respond</span><span>6 extra crew hours</span><span>${money(6*s.labor)} added cost</span></div>
        ${rev==="original" ? button("Register bulletin","bulletin","primary") : disputed ?
          '<h3>Confirm the controlling terms</h3><p>Adopting the signed bulletin replaces the training draft and retires its evidence. Client clarification C-12 preserves the original terms. Both require a fresh review.</p><div class="controls">'+
            button("Adopt bulletin","adopt","primary")+button("Use signed clarification","clarify")+'</div>' :
          '<p class="check">'+(active ? "The revised terms now control §4.3." : "Clarification C-12 preserves June 12 and the 60-minute plan.")+'</p>'}
      </section>
      <section class="sheet"><h2>Training review</h2>
        <p>Owner &nbsp; <b>${escape(workshop.owner)}</b> &nbsp; / &nbsp; ${workshop.reviewed?"Reviewed":"Open"}</p>
        ${active && !s.workshop ? '<p>Attach a revised order for all twelve locations. This replaces the current training response and supplies supporting evidence.</p>' + button("Book extended workshop","workshop","primary") :
          disputed ? "<p>Resolve the bulletin above before signing off.</p>" : button("Open §4.3","row:4.3")}
      </section></div>
      <div class="stack"><section class="sheet timeSheet"><h2>Submission window</h2>
        <strong>${room}</strong><p>Due ${s.due} PT</p>
        <div class="deadlineTrack"><i style="width:${progress}%"></i></div>
        <small>Simulator clock &nbsp; ${s.now} PT</small>
        <p>Allow ${s.runway} hours for the remaining reviews and production. Advancing time reopens the lead decision.</p>
        <div class="controls">${[4,12,24,48].filter(h=>h+s.elapsed<=168).map(h=>button("+"+h+"h","clock:"+h)).join("")}</div>
        ${active && !s.extension ? button("Apply 48h client extension","extension","attach") : s.extension ? '<p>Signed extension E-02 is active.</p>' : ""}
      </section>${owners()}${button("View bid decision","strategy","primary")}</div>
    </div>`;
  }

  paper.innerHTML = section==="strategy" ?
    heading("Bid decision","Meridian Hotels / RFP 24-07") + '<div class="gridMain"><div class="stack">'+scorecard()+economics()+'</div><div class="stack">'+lead()+owners()+'</div></div>' :
    heading("Amendments","Compare buyer revisions and recheck the submission window.")+amendments();
  if (section==="strategy") bindEstimate();
  paper.querySelectorAll("[data-do]").forEach(btn=>btn.onclick=()=>{
    const [action,arg] = btn.dataset.do.split(":");
    if (action==="row") return select(arg);
    if (action==="terms" || action==="strategy") return changeSection(action);
    if (action==="history") return log();
    if (action==="reset") return reset();
    if (action==="clock") return submit("advance",{hours:Number(arg)});
    if (action==="adopt" || action==="clarify") return submit("resolve",{choice:action==="adopt" ? "adopted" : "clarified"});
    if (action==="bid" || action==="decline") {
      open(action==="bid" ? "Authorize release" : "Record no bid",`
        <p>Save the lead’s assessment for the current score of ${s.score}/100. Changes to this case require a new decision.</p>
        <form id="ruling"><label>Committee lead<select name="lead">${s.leads.map(n=>'<option>'+n+'</option>').join("")}</select></label>
        <label>Decision rationale<textarea name="note" required minlength="8" maxlength="500" placeholder="Give the reasons for this decision."></textarea></label>
        <button class="primary" type="submit">Record decision</button></form>`);
      $("ruling").onsubmit=e=>{
        e.preventDefault();
        submit("ruling",{decision:action,...Object.fromEntries(new FormData(e.currentTarget))});
      };
      return;
    }
    submit(action);
  });
}
