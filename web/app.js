"use strict";
const $ = selector => document.querySelector(selector);
const main = $("main"), drawer = $("#drawer");
const page = document.body.dataset.page;
const token = location.hash.slice(1) || sessionStorage.getItem("access") || "";
const role = token.split(":")[0];
const volunteer = ["visit", "claim"].includes(role);
if(volunteer) document.title="Volunteer visit · HIMAKAVACH";
if (location.hash) {
  sessionStorage.setItem("access", token);
  history.replaceState(null, "", location.pathname);
}
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({
  "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"
})[c]);
const icon = name => `<svg class="icon" aria-hidden="true"><use href="icons.svg#` + name + `"/></svg>`;
const tiers = ["All households", "Contact now", "Visit tonight", "Call today", "Watch"];
const symbols = ["people", "alert", "home", "phone", "eye"];
const stages = {watch:"Monitoring", starting:"Family pending", family:"Awaiting Priya", closure:"Priya handling",
  backup:"Awaiting backup", backupClosure:"Backup handling", ngo:"Visit needed", urgent:"Contact now",
  claimed:"Visit claimed", call:"Call needed", completed:"Completed", "consent required":"Consent required"};
const date = sec => sec ? new Date(sec * 1000).toLocaleString("en-IN", {
  hour:"2-digit", minute:"2-digit", hour12:true, timeZone:"Asia/Kolkata"
}) + " IST" : "Unavailable";
const pill = n => `<span class="pill p`+n+`">P`+n+` · `+tiers[n]+`</span>`;
const ward = h => h.ward.replace("ward-", "Ward ");
const synthetic = `<span class="synthetic">synthetic = true</span>`;
let timer, toastTimer, offset = 0;
const now = () => Math.floor(Date.now()/1000) + offset;
function notify(message, error=false) {
  const notice = $("#notice");
  notice.className = error ? "bad" : "";
  notice.textContent = message;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => notice.textContent = "", 5500);
}
async function api(path, data={}, bearer=token) {
  const response = await fetch(window.API_BASE + "/api/" + path, {
    method:"POST", headers:{"Content-Type":"application/json", Authorization:"Bearer " + bearer},
    body: JSON.stringify(data), cache:"no-store", signal:AbortSignal.timeout(25000)
  });
  const result = await response.json();
  if (!response.ok) throw Object.assign(new Error(result.message || "Please try again."), {status:response.status});
  offset = result.now - Math.floor(Date.now()/1000);
  if ($("#mode")) $("#mode").textContent = result.mode;
  return result;
}
const pages = [["index","grid","NGO console"],["parent","heart","Parent check-in"],["priya","people","Priya’s view"]];
$("header").innerHTML = `<div class="wrap top"><div class="brand"><img src="logo.svg" alt="">HIMAKAVACH</div>` +
  (role === "ngo" ? `<nav>` + pages.map(([name,sym,label]) =>
    `<a href="`+name+`.html" `+(page === name ? 'aria-current="page"' : '')+`>`+icon(sym)+label+`</a>`).join("")+`</nav>` : "") +
  `<div class="identity"><span class="avatar">HP</span><div>HackPulse<small id="mode">Winter outreach</small></div></div></div>`;
const foot = `<footer>`+icon("info")+` Ward-to-district mapping is a demo assumption. All households are synthetic.</footer>`;
function fail(error) {
  clearInterval(timer);
  main.innerHTML = `<div class="narrow panel"><h1>` + (error.status === 409 ? "Link already used or expired" : "Couldn’t open this view") +
    `</h1><p>` + esc(error.message) + `</p><button onclick="location.reload()">Try again</button></div>`;
}
function evidence(h) {
  const lines = Object.entries(h.evidence || {}).map(([field, item]) =>
    `<li><b>`+esc(field)+` · `+esc(item.value)+`</b><br><mark>“`+esc(item.quote)+`”</mark><small>Reported, unconfirmed · `+esc(item.source)+`</small></li>`);
  for (const phrase of h.emergency || []) lines.push(`<li>Urgent phrase · <mark>`+esc(phrase)+`</mark></li>`);
  for (const item of h.dropped || []) lines.push(`<li>`+esc(item.field)+` dropped · unknown, unsupported quote</li>`);
  return lines.length ? `<ul class="facts">`+lines.join("")+`</ul>` : `<p>No reported risk phrases. The current assessment uses registry and weather data.</p>`;
}
function audit(h) {
  return [...h.audit].reverse().map(a=>`<div class="pair"><span>`+esc(a.event)+`</span><small>`+date(a.at)+`</small></div>`).join("") ||
    "<p>No recent activity.</p>";
}

let state, selected=0, limit=Number(localStorage.getItem("capacity") || 5), search="", area="";
function consoleShell() {
  main.innerHTML = `<div class="wrap">
    <div class="heading"><div><h1>Visit queue</h1><p>Prioritise household outreach across Shimla district.</p></div>
    <div class="capacity"><div>`+icon("people")+` Volunteer capacity</div>
      <div class="stepper"><button aria-label="Decrease capacity" id="dec">`+icon("minus")+`</button><output id="capacity"></output><button aria-label="Increase capacity" id="inc">`+icon("plus")+`</button></div>
    </div></div>
    <section id="weather" class="landscape"></section>
    <div id="tiers"></div>
    <section class="table panel"><div class="toolbar"><div class="tabletitle"><h2>Households</h2><span id="count"></span></div>
      <div class="filters"><label class="search">`+icon("search")+`<input type="search" placeholder="Search household ID" aria-label="Search household ID"></label>
      <select aria-label="Filter ward"><option value="">All wards</option></select>
      <button class="outline square" aria-label="Refresh queue" title="Refresh queue" id="refresh">`+icon("refresh")+`</button></div>
    </div><div class="scroll"><table><thead><tr><th>Rank</th><th>Household</th><th>Priority</th><th>Main reason</th><th>Score</th><th>Status</th><th><span class="sr">Details</span></th></tr></thead><tbody></tbody></table></div>
    <div id="tablefoot"></div></section>` + foot + `</div>`;
  $("input").oninput=e=>{ search=e.target.value.toLowerCase().trim(); renderRows(); };
  $("select").onchange=e=>{area=e.target.value; renderRows();};
  for (const [id,delta] of [["#dec",-1],["#inc",1]]) $(id).onclick=()=>{
    limit=Math.min(state.rows.length, Math.max(0,limit+delta));
    localStorage.setItem("capacity",limit);
    renderRows();
  };
  $("#refresh").onclick=()=>loadQueue(true).catch(e=>notify(e.message,true));
  $("#tiers").onclick=e=>{
    const btn=e.target.closest("button");
    if(btn){selected=Number(btn.dataset.tier);renderRows();}
  };
  $("tbody").onclick=e=>{
    const row=e.target.closest("[data-id]");
    if(row) showWhy(row.dataset.id);
  };
}
function renderRows() {
  if(!state) return;
  $("#capacity").textContent=limit;
  $("#dec").disabled=limit<=0;
  $("#inc").disabled=limit>=state.rows.length;
  $("#tiers").innerHTML=tiers.map((label,i)=>`<button data-tier="`+i+`" class="tier p`+i+`" aria-pressed="`+(selected===i)+`"><span class="disc">`+icon(symbols[i])+`</span><span><small>`+(i?"P"+i+" · ":"")+label+`</small><strong>`+
    state.rows.filter(r=>!i||r.tier===i).length+`</strong></span></button>`).join("");
  const rows=state.rows.filter(h=>(!area||h.ward===area)&&(!selected||selected===h.tier)&&h.householdId.toLowerCase().includes(search));
  $("#count").textContent=rows.length;
  let cut=false;
  $("tbody").innerHTML=rows.map(h=>{
    const risk = Object.keys(h.factors).sort((a,b)=>Number(/Unreliable|Unanswered/.test(b))-Number(/Unreliable|Unanswered/.test(a)));
    const reason = h.emergency[0] || (h.tier===4 || !risk.length ? h.reason : risk.slice(0,2).join(" · "));
    const line = !cut && h.rank>limit;
    if(line) cut=true;
    return (line?`<tr class="cut"><td colspan="7"><div>`+icon("people")+` Capacity limit · `+limit+` visits</div></td></tr>`:"")+
    `<tr data-id="`+h.householdId+`"><td><span class="rank `+(h.rank<=limit?"in":"")+`">`+h.rank+`</span></td>
    <td><b>`+h.householdId+`</b><small>`+ward(h)+(h.householdId==="HH-014"?" · Demo parent":"")+`</small></td>
    <td>`+pill(h.tier)+(h.unknown.length?` <abbr title="Missing `+h.unknown.join(", ")+`">INC</abbr>`:"")+`</td>
    <td class="reason">`+esc(reason)+`</td><td><b>`+h.score+`</b></td>
    <td><span class="status `+h.stage.split(" ")[0]+`">`+esc(stages[h.stage])+`</span></td>
    <td><button class="why" aria-label="Why is `+h.householdId+` ranked here?">Why? `+icon("chev")+`</button></td></tr>`;
  }).join("") || `<tr><td colspan="7" class="empty">No households match these filters.</td></tr>`;
  $("#tablefoot").innerHTML=`<span>Ranks use the full queue · `+state.rows.length+` households</span>`+synthetic;
}
async function loadQueue(refresh=false) {
  const data=await api("queue");
  if(!state) {
    for(const w of [...new Set(data.rows.map(h=>h.ward))].sort()) $("select").add(new Option(ward({ward:w}),w));
  }
  const changed=JSON.stringify(state?.rows)!==JSON.stringify(data.rows);
  state=data;
  const {warning:w,forecast:f,district,sources}=data.weather;
  const stale=w.stale||w.validUntil<=now();
  $("#weather").innerHTML=`<div class="weather-title">`+icon("snow")+`<h2>`+esc(w.event)+` warning</h2>
    <span class="flag">`+(w.test?"TEST":esc(w.source))+`</span></div>
    <p>`+icon("pin")+esc(district)+`, Himachal Pradesh <span class="dot">·</span> `+icon("clock")+date(w.retrievedAt)+`</p>
    <button class="weather-more">`+(stale?"Stale / unverified":"Source details")+icon("chev")+`</button>`;
  $(".weather-more").onclick=()=>openDrawer("Weather sources",
    `<h3>`+esc(w.source)+` · `+esc(w.event)+`</h3><p>Retrieved `+date(w.retrievedAt)+` · Valid until `+new Date(w.validUntil*1000).toLocaleString("en-IN",{timeZone:"Asia/Kolkata"})+` IST</p>`+
    Object.entries(sources).map(([key,val])=>`<div class="pair">`+esc(key)+`<b>`+esc(val)+`</b></div>`).join("")+
    `<h3>Open-Meteo · forecast, not official</h3><p>`+(f.minimum===null?"Unavailable":"24-hour apparent low "+f.minimum+" °C")+
    (f.stale?" · Stale / unverified":" · "+date(f.retrievedAt))+`</p>`+foot);
  if(changed||refresh) renderRows();
  if(refresh) notify("Queue refreshed");
}

function openDrawer(title, body) {
  drawer.innerHTML=`<div class="drawer-top"><h2>`+esc(title)+`</h2><button class="square outline" aria-label="Close details">`+icon("close")+`</button></div><div class="details">`+body+`</div>`;
  drawer.querySelector("button").onclick=()=>drawer.close();
  drawer.showModal();
  drawer.scrollTop=0;
}
drawer.onclick=e=>{ if(e.target===drawer && e.clientX<drawer.getBoundingClientRect().left) drawer.close(); };
function showWhy(id) {
  const h=state.rows.find(r=>r.householdId===id);
  const ex=state.example, w=state.weather.warning;
  const eligible=["ngo","urgent"].includes(h.stage)&&h.ngoShareConsent;
  openDrawer("Why rank #"+h.rank+"?",
    `<div class="pair"><strong>`+id+` · `+ward(h)+`</strong>`+pill(h.tier)+`</div>
    <p>`+esc(h.reason)+`</p>
    <div class="tags">`+h.rules.map(r=>`<code>`+r+`</code>`).join("")+synthetic+`</div>
    <p>`+esc(w.source)+` · `+esc(w.event)+(w.stale?" · Stale / unverified":"")+`</p>`+
    (h.unknown.length?`<p>Missing information · `+esc(h.unknown.join(", "))+`</p>`:"")+
    `<h3>Visit handoff</h3><div id="invite">`+(eligible?`<button id="make">`+icon("link")+` Create volunteer link</button>`:
    `<p>`+(h.ngoShareConsent?esc(stages[h.stage])+" · Available once a visit is requested.":"NGO sharing consent required.")+`</p>`)+`</div>
    <h3>Score breakdown · `+h.score+` points</h3>`+
    Object.entries(h.factors).map(([key,val])=>`<div class="pair">`+esc(key)+`<b>+`+val+`</b></div>`).join("")+
    `<details><summary>All ranking weights</summary><p>Priority first, then highest score. Household ID breaks ties.</p>`+
    Object.entries(state.weights).map(([key,val])=>`<div class="pair">`+esc(key)+`<b>+`+val+`</b></div>`).join("")+
    `</details><h3>Evidence</h3>`+evidence(h)+
    `<details><summary>Dropped field example · TEST</summary><p>“`+esc(ex.text)+`” does not support <mark>`+esc(ex.quote)+`</mark>. Power stays unknown.</p></details>
    <h3>Registry and reported facts</h3><p>Age `+esc(h.ageBand)+" · "+(h.livesAlone?"Lives alone":"Shared home")+" · "+esc(h.mobility)+` mobility</p>
    <p>Heating · `+h.heating+"<br>Power · "+h.power+"<br>Supplies · "+h.supplies+`</p>
    <h3>Activity</h3>`+audit(h));
  if(eligible) $("#make").onclick=async()=>{
    try {
      const {url,expires}=await api("invite",{hid:id});
      const href=new URL(url,location.href).href;
      $("#invite").innerHTML=`<small>Single claim · Expires `+date(expires)+`</small><input readonly aria-label="Volunteer link" value="`+esc(href)+`"><button id="copy">Copy link</button> <a class="textlink" target="_blank" rel="noopener" href="`+esc(href)+`">Open handoff ↗</a>`;
      $("#copy").onclick=async()=>{
        try {await navigator.clipboard.writeText(href); $("#copy").textContent="Copied"; }
        catch { $("#invite input").select(); $("#copy").textContent="Select and copy"; }
      };
    } catch(e){ $("#invite").textContent=e.message; }
  };
}
function card(title,subtitle,body) {
  main.innerHTML=`<div class="narrow"><div class="landscape intro"><h1>`+title+`</h1><p>`+subtitle+`</p></div>
    <section class="panel familycard">`+body+`</section>`+foot+`</div>`;
}
function message(text, bad=false) {
  $("#message").className=bad?"bad":"good";
  $("#message").textContent=text;
}
const messageBox = `<div id="message" role="status"></div>`;
async function parentView(result) {
  const h=result||await api("parent");
  const recording=h.voice && window.MediaRecorder?.isTypeSupported("audio/webm") && navigator.mediaDevices;
  card("How are you today?", h.householdId+" · "+ward(h)+" · Shimla",messageBox+
    `<div class="pair">`+pill(h.tier)+synthetic+`</div>`+
    (result?evidence(h):"")+(h.guidance?`<p class="bad">`+esc(h.guidance)+`</p>`:"")+
    `<form><label for="text">Send a check-in</label>
    <p>Tell Priya about your heating, power or supplies.</p>
    <textarea id="text" required maxlength="1000" rows="5" placeholder="Write your message here…"></textarea>
    <div class="actions"><button type="submit">`+icon("send")+`Send check-in</button>`+
    (recording?`<button type="button" class="outline" id="voice">`+icon("mic")+`Record voice</button>`:"")+
    `</div></form><p>Latest check-in · `+(h.receivedAt?date(h.receivedAt):esc(h.checkin))+`</p>`+
    (h.tip?`<p>`+esc(h.tip.text)+` <a href="`+esc(h.tip.source)+`">IMD</a></p>`:"")+
    `<small>Synthetic demo. Use fictional details only. For immediate danger, contact local emergency services.</small>`);
  if(result) message("Check-in received. "+h.reason+".");
  $("form").onsubmit=async e=>{
    e.preventDefault();
    const button=$("button[type=submit]");
    button.disabled=true;
    try {await parentView(await api("checkin",{text:$("#text").value,id:crypto.randomUUID()}));}
    catch(err){message(err.message,true);button.disabled=false;}
  };
  if(recording) $("#voice").onclick=record;
}
async function record() {
  const btn=$("#voice");
  let stream;
  try {
    stream=await navigator.mediaDevices.getUserMedia({audio:true});
    const recorder=new MediaRecorder(stream,{mimeType:"audio/webm"});
    const chunks=[];
    recorder.ondataavailable=e=>chunks.push(e.data);
    recorder.onstop=async()=>{
      stream.getTracks().forEach(t=>t.stop());
      btn.disabled=true;
      message("Transcribing your check-in…");
      try {
        const {post,job}=await api("voice/upload");
        const form=new FormData();
        for(const [k,v] of Object.entries(post.fields)) form.append(k,v);
        form.append("file",new Blob(chunks,{type:"audio/webm"}),"checkin.webm");
        if(!(await fetch(post.url,{method:"POST",body:form})).ok) throw Error();
        await api("voice/start",{job});
        for(let i=0;i<45;i++){
          await new Promise(done=>setTimeout(done,3000));
          const response=await api("voice/status",{job});
          if(response.status==="done") return parentView(await api("parent"));
          if(response.status==="failed") break;
        }
        throw Error();
      } catch {
        message("Voice could not be confirmed. Check the latest status or send a typed check-in.",true);
        btn.textContent="Record voice";btn.disabled=false;btn.onclick=record;
      }
    };
    recorder.start();
    btn.textContent="Stop and send";
    btn.onclick=()=>{if(recorder.state==="recording") recorder.stop();};
    setTimeout(()=>{if(recorder.state==="recording") recorder.stop();},30000);
    message("Recording up to 30 seconds…");
  } catch {stream?.getTracks().forEach(t=>t.stop());message("Microphone unavailable. Please type your message.",true);}
}

let lastFamily="", busy=false, resultMessage="";
async function familyView() {
  if(busy) return;
  const h=await api("family");
  if(busy) return;
  const key=JSON.stringify([h.stage,h.action,h.audit,h.tier,h.now>=h.expires]);
  if(lastFamily===key) return;
  lastFamily=key;
  const closing=h.stage.toLowerCase().includes("closure");
  card(h.stage.startsWith("backup")?"Backup contact":"Priya’s view",h.householdId+" · "+ward(h)+" · Shimla",
    messageBox+`<div class="pair">`+pill(h.tier)+synthetic+`</div><h2>`+esc(stages[h.stage])+`</h2>
    <p>`+esc(h.reason)+`</p>`+evidence(h)+
    (h.tier===1?`<p class="bad">Contact local emergency services now for immediate danger.</p>`:"")+
    (h.action?`<p>Respond by `+date(h.expires)+` <b id="remaining"></b></p>`+
     (closing?"<p>Confirm only after checking that all reported issues are resolved.</p>":"")+
     `<div class="actions"><button data-action="`+(closing?"resolved":"handle")+`">`+icon("check")+
     (closing?"Confirm resolved":"I’m handling it")+`</button><button class="outline" data-action="ngo" `+
     (h.ngoShareConsent?"":"disabled")+`>Request NGO now `+icon("arrow")+`</button></div>`+
     (h.ngoShareConsent?"":"<p>NGO sharing consent required.</p>"):"")+
    "<h3>Activity</h3>"+audit(h));
  if(resultMessage) message(resultMessage);
  if(h.action) {
    const counter=$("#remaining");
    const count=setInterval(()=>{
      if(!counter.isConnected) return clearInterval(count);
      counter.textContent="· "+Math.max(0,h.expires-now())+"s left";
    },300);
    document.querySelectorAll("[data-action]").forEach(btn=>btn.onclick=async()=>{
      if(busy)return;
      busy=true;
      try {
        await api("callback",{action:btn.dataset.action},h.action);
        resultMessage="Response received.";
        if(role==="wait"){
          clearInterval(timer);
          $(".actions").remove();
          message(resultMessage+" Watch for the next signed link.");
          return;
        }
        lastFamily="";
      } catch(e){resultMessage="";message(e.message,true);return;}
      finally{busy=false;}
      await familyView();
    });
  }
}
async function visitView() {
  const claimed=role==="claim";
  const h=await api(claimed?"card":"preview");
  card(claimed?"Visit handoff":"Volunteer visit",h.householdId+" · "+ward(h),messageBox+
    `<div class="pair">`+pill(h.tier)+synthetic+`</div><h2>`+esc(h.reason)+`</h2>`+
    (claimed?`<h3>`+esc(h.name)+` · Age `+h.age+`</h3><p>`+esc(h.address)+`<br>`+esc(h.access)+`</p>`+
     evidence(h)+`<h3>Approved checks</h3><p>`+h.checks.map(esc).join(" ")+`</p><p class="bad">`+esc(h.avoid)+`</p>
     <form><label for="outcome">Visit outcome</label><select id="outcome" required><option value="">Choose outcome</option>
     <option value="completed">Completed · all issues confirmed resolved</option>
     <option value="unreachable">Unable to reach</option><option value="escalate">Needs escalation</option></select>
     <button>Submit outcome</button></form><p>Handoff expires at `+date(h.expires)+`.</p>`:
     `<p>Claim this visit to see the address and approved checks.</p><button id="claim">Claim visit `+icon("arrow")+`</button>`));
  if(!claimed) {
    $("#claim").onclick=async()=>{
      try {
        const result=await api("claim");
        sessionStorage.setItem("access",result.token);
        location.reload();
      } catch(e){message(e.message,true);}
    };
    return;
  }
  const end=text=>{
    clearTimeout(timer);
    sessionStorage.removeItem("access");
    card("Visit handoff",h.householdId,"<p>"+esc(text)+"</p>");
  };
  timer=setTimeout(()=>end("Access has expired."),Math.max(0,h.expires-now())*1000);
  window.addEventListener("pageshow",()=>{if(now()>=h.expires) end("Access has expired.");});
  $("form").onsubmit=async e=>{
    e.preventDefault();
    try { await api("outcome",{outcome:$("#outcome").value});end("Visit outcome recorded."); }
    catch(err){if(err.status===403) end(err.message);else message(err.message,true);}
  };
}

async function start() {
  if(volunteer) return visitView();
  if(page==="parent") return parentView();
  if(page==="priya") {
    await familyView();
    timer=setInterval(()=>familyView().catch(e=>{
      if(e.status===409){clearInterval(timer);$(".actions")?.remove();message(e.message,true);}
      else notify(e.message,true);
    }),2500);
    return;
  }
  consoleShell();
  await loadQueue();
  timer=setInterval(()=>loadQueue().catch(e=>notify(e.message,true)),5000);
}
start().catch(fail);
