(() => {
  "use strict";
  const $ = selector => document.querySelector(selector);
  const modal = $("#modal");
  const escape = value => String(value).replaceAll("&", "&amp;").replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#39;");
  const icons = {
    check: "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M7 12l3 3 7-7",
    wait: "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M12 7v6m0 4h.01",
    book: "M4 2h11l5 5v15H4zM14 2v6h6M8 12h8m-8 4h5",
    clip: "M7 13l8-8a4 4 0 1 1 6 6L10 21a6 6 0 1 1-8-9L13 2M6 14a2 2 0 1 0 3 3l8-8",
  };
  const icon = name => '<svg aria-hidden="true" class="' + name + '" viewBox="0 0 24 24"><path d="' + icons[name] + '"/></svg>';
  const hotel = '<svg viewBox="0 0 48 40" aria-hidden="true"><path d="M2 37h44M5 37V14l9-4v27M34 37V10l9 4v23M14 12V6l10-4 10 4v6M21 37V26h6v11M9 19v3m0 4v3m30-10v3m0 4v3M19 11v3m5-3v3m5-3v3m-10 4v3m5-3v3m5-3v3"/></svg>';
  let model, current = "4.2", busy = false, timer, section = "proposal";
  const row = () => model.report.rows.find(item => item.id === current);
  const source = id => [...model.docs, ...model.report.supplements].find(doc => doc.id === id);
  const pending = () => $("#answer") && ($("#answer").value !== row().answer ||
    $("#owner").value !== row().owner || ($("#reference") && $("#reference").value !== (row().refs[0] || "")));

  function toast(text) {
    clearTimeout(timer);
    $("#message").textContent = text;
    $("#message").hidden = false;
    timer = setTimeout(() => { $("#message").hidden = true; }, 3600);
  }

  function open(title, html) {
    $("#dialogtitle").textContent = title;
    $("#bodytext").innerHTML = html;
    if (!modal.open) modal.showModal();
  }

  async function request(path, options) {
    const response = await fetch("api/" + path, options);
    const body = await response.json();
    if (!response.ok) throw new Error(body.detail || "Please reload this bid.");
    return body;
  }

  async function submit(action, data = {}, next = current) {
    if (busy) return;
    busy = true;
    $("#desk").inert = true;
    $("#business").inert = true;
    $("#sections").inert = true;
    $("#appUtilities").inert = true;
    try {
      model = await request("action", {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({version: model.version, action, data: {id: current, ...data}})
      });
      current = next;
      if (action === "__reset__" || action === "import") section = "proposal";
      modal.close();
      render();
      toast(action === "__reset__" ? "Demo restored" : model.history.at(-1)?.summary || "Saved");
      return model;
    } catch (error) {
      modal.close();
      toast(error.message);
    } finally {
      busy = false;
      $("#desk").inert = false;
      $("#business").inert = false;
      $("#sections").inert = false;
      $("#appUtilities").inert = false;
    }
  }

  function discard(next) {
    if (!pending()) return next();
    open("Discard unsaved edits?", '<p>Save your response first to keep these changes.</p><button class="primary" id="keep">Keep editing</button><button id="discard">Discard changes</button>');
    $("#keep").onclick = () => modal.close();
    $("#discard").onclick = () => {modal.close(); render(); next();};
  }

  function select(id) {
    discard(() => {
      const moving = section !== "proposal";
      current = id; section = "proposal"; render();
      if (moving) window.scrollTo(0, 0);
      $("#prev").focus({preventScroll:true});
    });
  }

  function changeSection(target) {
    if (section === target) return;
    discard(() => { section = target; render(); window.scrollTo(0, 0); });
  }
  document.querySelectorAll("[data-section]").forEach(btn => {
    btn.onclick = () => changeSection(btn.dataset.section);
  });

  function render() {
    $("#desk").hidden = section !== "proposal";
    $("#business").hidden = section === "proposal";
    renderStrategy({model, section, select, changeSection, submit, escape, open,
      reset: () => $("#reset").click(), log: () => $("#log").click()});
    const {rows, reviewed, sites, owners, options} = model.report;
    const active = row();
    const i = rows.indexOf(active);
    const attached = model.state.partner;
    const imported = active.id.startsWith("A");
    $("#progress").textContent = reviewed + " of " + rows.length;
    $("#meter").innerHTML = rows.map(r => '<i class="' + (r.reviewed ? "filled" : "") + '"></i>').join("");
    $("#outline").innerHTML = rows.map(r => `
      <button data-id="${r.id}" aria-current="${r.id === current}">
        <span class="num">${r.id}</span>
        <span>${escape(r.title)}<small>${escape(r.owner)}</small></span>
        ${icon(r.reviewed ? "check" : "wait")}
      </button>`).join("");
    $("#outline").querySelectorAll("button").forEach(b => b.onclick = () => select(b.dataset.id));
    const selected = $('#outline [aria-current=true]');
    const list = $("#outline");
    if (list.scrollWidth > list.clientWidth) list.scrollLeft = selected.offsetLeft - list.offsetLeft - 20;
    $("#upload").disabled = rows.length > 5;
    $("#prev").disabled = !i;
    $("#prev").onclick = () => select(rows[i-1].id);
    $("#next").disabled = i === rows.length-1;
    $("#next").onclick = () => select(rows[i+1].id);
    $("#page").textContent = "Clause " + (i+1) + " of " + rows.length;
    $("#status").className = active.reviewed ? "check" : "wait";
    $("#status").textContent = active.reviewed ? "Reviewed" : active.gaps ? active.gaps + " site gaps" : "Needs review";

    $("#paper").className = active.reviewed ? "approved" : "";
    $("#paper").innerHTML = `
      <div class="meta"><div class="signature">${hotel} Meridian Hotels</div><span>${escape(active.source)}</span></div>
      <h1><span>§${active.id}</span>${escape(active.title)}</h1>
      <blockquote><mark>${escape(active.clause)}</mark></blockquote>
      <label for="answer">Calder Coffee response</label>
      <textarea id="answer" maxlength="2500" placeholder="Write a response supported by the selected evidence.">${escape(active.answer)}</textarea>
      ${imported ? '<label for="reference" class="fieldlabel">Evidence</label><select id="reference"><option value="">Choose a source</option>' + options.map(k => '<option value="' + k + '" ' + (active.refs.includes(k) ? "selected" : "") + '>' + escape(source(k).title) + '</option>').join("") + '</select>' : ""}
      <div class="row">
        <div class="reviewer"><label for="owner">Owner</label>
        <select id="owner">${owners.map(n => '<option ' + (n===active.owner ? "selected" : "") + '>' + escape(n) + '</option>').join("")}</select></div>
        <div class="actions" id="decide"></div>
      </div>`;
    function decision() {
      const target = $("#decide");
      if (pending()) {
        const assign = $("#answer").value === active.answer && (!imported || $("#reference").value === (active.refs[0] || ""));
        target.innerHTML = '<button id="undo">Undo</button><button class="primary" id="save">' + (assign ? "Assign owner" : "Save edits") + '</button>';
        $("#undo").onclick = render;
        $("#save").onclick = () => submit(assign ? "assign" : "save", {
          answer:$("#answer").value, owner:$("#owner").value, ref:$("#reference")?.value
        });
      } else if (active.gaps) {
        target.innerHTML = '<button class="ghost" id="fix">Review gaps</button>';
        $("#fix").onclick = () => {$("#agreement").scrollIntoView({block:"center"}); $("#agreement").focus();};
      } else if (active.id === "4.3" && !active.ready) {
        target.innerHTML = '<button class="ghost" id="terms">Review amendments</button>';
        $("#terms").onclick = () => changeSection("terms");
      } else if (active.reviewed) {
        target.innerHTML = '<button class="ghost" id="reopen">Reopen review</button>';
        $("#reopen").onclick = () => submit("reopen");
      } else {
        target.innerHTML = '<button class="primary" id="approve" ' + (active.ready ? "" : "disabled") + '>Approve response</button>';
        $("#approve").onclick = () => submit("approve");
      }
    }
    const details = id => `<details open><summary class="source">${icon("book")}${escape(source(id).title)}</summary>
      <p>${escape(source(id).text)}</p></details>`;
    const evidence = () => {
      const refs = imported ? [$("#reference").value].filter(Boolean) : active.refs;
      $("#evidence").innerHTML = `<h2>Supporting evidence</h2>
      ${active.id === "4.2" ? `<div class="coverage">
        <h3 class="${attached ? "check" : "wait"}">${sites.filter(Boolean).length} of 12 hotels covered</h3>
        <div class="sites">${sites.map((ref,n) => {
          const id = String(n+1).padStart(2,"0");
          const text = "Hotel " + id + " • " + (ref ? source(ref).title : "No coverage");
          return '<span title="' + text + '" aria-label="' + text + '" class="' + (!ref ? "gap" : ref==="MAP" ? "internal" : "external") + '">' + id + '</span>';
        }).join("")}</div>
        <p>${attached ? "Northline covers hotels 11 and 12. Review the revised response before export." : "Hotels 11 and 12 need a signed service agreement before you can promise four-hour coverage."}</p>
        <button id="agreement" class="attach">${icon("clip")}${attached ? "Remove agreement" : "Add signed agreement"}</button>
      </div>` : ""}
      ${active.id === "4.3" && !active.ready ? '<p>Resolve the new training terms on the Amendments tab before approving this response.</p>' : ""}
      ${refs.length ? refs.map(details).join("") : imported ? "<p>Choose an evidence source, then check it against the imported clause.</p>" : ""}`;
      if ($("#agreement")) $("#agreement").onclick = () => {
        const update = () => submit("partner",{signed: !attached});
        if (pending() || active.reviewed || active.answer !== active.refs.map(id => source(id).text.split(" Valid only")[0]).join(" ")) {
          open("Replace the response?", '<p>Changing the agreement replaces this draft with the new coverage terms and reopens its review.</p><button class="primary" id="replace">Replace response</button>');
          $("#replace").onclick = update;
        } else update();
      };
    };
    evidence();
    decision();
    $("#owner").onchange = $("#answer").oninput = decision;
    if (imported) $("#reference").onchange = () => {decision(); evidence();};
  }

  $("#export").onclick = () => {
    if (pending()) return toast("Save or undo your edits first.");
    const waiting = model.report.rows.filter(r => !r.reviewed);
    if (waiting.length) {
      open("Review required", `<p>${waiting.length} of ${model.report.rows.length} responses still need review before export.</p>` +
        waiting.map(r => `<button class="ghost" data-go="${r.id}">§${r.id} ${escape(r.title)}</button>`).join(""));
      modal.querySelectorAll("[data-go]").forEach(btn => btn.onclick = () => {
        modal.close(); select(btn.dataset.go);
      });
      return;
    }
    if (!model.report.ready) {
      const reason = model.report.strategy.issues[0] || "The committee lead must authorize this bid.";
      open("Release on hold", '<p>' + escape(reason) + '</p><button class="primary" id="inspect">Open bid decision</button>');
      $("#inspect").onclick = () => {modal.close(); changeSection("strategy");};
      return;
    }
    open("Export reviewed bid", '<p>All responses have been reviewed. Save a local copy for your proposal team.</p><button class="primary" data-kind="txt">Download proposal (.txt)</button><button class="ghost" data-kind="csv">Download compliance matrix (.csv)</button>');
    modal.querySelectorAll("[data-kind]").forEach(btn => btn.onclick = async () => {
      const kind = btn.dataset.kind;
      const result = await submit("export",{kind});
      if (!result) return;
      const link = document.createElement("a");
      link.href = URL.createObjectURL(new Blob(["\ufeff",result.state.export.content],{type:(kind === "txt" ? "text/plain" : "text/csv") + ";charset=utf-8"}));
      link.download = "Meridian-RFP-24-07." + kind;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 10000);
    });
  };
  $("#log").onclick = () => open("Review history", model.history.length ?
    model.history.slice().reverse().map(h => `<article><strong>${escape(h.summary)}</strong><small>${escape(h.at)}</small></article>`).join("") :
    "<p>Four responses came pre-reviewed. New decisions and exports will appear here.</p>");
  $("#reset").onclick = () => {
    open("Reset this demo?", '<p>Restore the original Meridian proposal, replacing local edits and imported clauses.</p><button class="primary" id="restore">Reset demo</button>');
    $("#restore").onclick = () => submit("__reset__",{}, "4.2");
  };
  $("#upload").onclick = () => discard(() => {
    open("Add an RFP addendum", `<p>Use synthetic plain text or a simple text PDF up to 5 MB. Add up to 12 obligations, one per line. Include “must”, “shall”, “mandatory” or “required”.</p>
    <p>Check the extracted clauses against your original. This rule-based scan can miss text. Imports persist until reset.</p>
    <input type="file" id="file" aria-label="Select RFP addendum" accept=".txt,.pdf"><p role="status" id="feedback"></p>
    <button class="primary" id="import">Import clauses</button>`);
    $("#import").onclick = async () => {
      const file = $("#file").files[0];
      if (!file || file.size > 5000000 || !/\.(pdf|txt)$/i.test(file.name)) {
        $("#feedback").textContent = "Choose a PDF or TXT file up to 5 MB."; return;
      }
      const feedback = $("#feedback");
      $("#import").disabled = true;
      feedback.textContent = "Reading addendum…";
      try {
        const result = await request("extract",{method:"POST",headers:{"Content-Type": /\.pdf$/i.test(file.name) ? "application/pdf" : "text/plain"},body:file});
        if (modal.open && feedback.isConnected) await submit("import",{text:result.text},"A1");
      } catch(error) {
        feedback.textContent = error.message;
        if ($("#import")) $("#import").disabled = false;
      }
    };
  });
  modal.querySelector(".close").onclick = () => modal.close();
  window.addEventListener("beforeunload", event => {
    if (model && pending()) {event.preventDefault(); event.returnValue = true;}
  });
  $("#desk").inert = true;
  request("state").then(result => {
    model = result; render(); $("#desk").inert = false; $("#sections").inert = false;
    $("#appUtilities").inert = false;
  }).catch(error => { $("#paper").textContent = "Unable to load this bid. " + error.message; });
})();
