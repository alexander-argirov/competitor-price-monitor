"use strict";
const $ = id => document.getElementById(id);
let all = [], selected = [], tableRows = [], page = 1, generation = 0;
let chartDays=0, chartHover=-1, chartPoints=[], chartGeometry=null;
const pageSize = 12;
const euro = n => new Intl.NumberFormat("en-IE", {style:"currency",currency:"EUR",minimumFractionDigits:2,maximumFractionDigits:3}).format(Number(n));
const amount = n => n === "" || n == null ? "—" : Number(n).toLocaleString("en-IE",{minimumFractionDigits:2,maximumFractionDigits:3});
const elem = (name, value, cls) => {const e=document.createElement(name); if(value!==undefined)e.textContent=value;if(cls)e.className=cls;return e;};
const text = (id, value) => {$(id).textContent=value;};
const sortedUnique = arr => [...new Set(arr)].sort((a,b)=>a.localeCompare(b));
function options(id, values, first) {
  const select=$(id), prior=select.value;
  select.replaceChildren();
  if(first)select.append(new Option(first,""));
  for(const value of values)select.append(new Option(value==="unspecified"?"Unspecified":value,value));
  if([...select.options].some(o=>o.value===prior))select.value=prior;
}
async function load() {
  if(!$("query-form").reportValidity())return;
  const token=++generation;
  const params=new URLSearchParams({barcode:$("barcode").value,country:$("country").value,since:$("since").value,limit:"1000"});
  $("refresh").disabled=true;
  $("error").hidden=true;
  $("status").className="status";text("status","Loading…");
  all=[];filter(true);
  try{
    const records=[];let total=null;
    for(let offset=0;offset<10000;offset+=1000){
      params.set("offset",String(offset));
      const response=await fetch("/open-prices/observations?"+params.toString(),{cache:"no-store"});
      if(!response.ok)throw Error("Server returned HTTP "+response.status);
      const payload=await response.json();
      if(token!==generation)return;
      if(!Array.isArray(payload.items)||!Number.isInteger(payload.total)||payload.total<0||payload.total>10000)throw Error("Unexpected or oversized result");
      if(total===null)total=payload.total;
      if(total!==payload.total)throw Error("Data changed while loading. Refresh and retry.");
      records.push(...payload.items);
      if(records.length>=total)break;
      if(!payload.items.length)throw Error("Incomplete result");
    }
    if(records.length!==total||new Set(records.map(r=>String(r.source_id))).size!==total)throw Error("Incomplete or overlapping result");
    if(token!==generation)return;
    all=records;
    options("shop",sortedUnique(all.map(r=>r.shop)),"All retailers");
    options("basis",sortedUnique(all.map(r=>r.price_basis)));
    $("status").className="status ok";text("status",all.length?"Data loaded":"No saved observations");
    filter(true);
  }catch(error){
    if(token!==generation)return;
    all=[];filter(true);
    text("error","Could not load observations: "+error.message);
    $("error").hidden=false;text("status","Load failed");
  }finally{if(token===generation)$("refresh").disabled=false;}
}
function filter(reset=false){
  if(reset)page=1;
  const shop=$("shop").value,basis=$("basis").value,discount=$("discount").value;
  selected=all.filter(r=>(!shop||r.shop===shop)&&(!basis||r.price_basis===basis)&&(!discount||r.discounted===(discount==="yes")));
  const ordered=[...selected].sort((a,b)=>Number(a.price)-Number(b.price));
  const dates=selected.map(r=>r.observed_date).sort(), newest=dates.at(-1), oldest=dates[0];
  text("product-name",all[0]?.name||"Product observations");
  text("coverage",oldest?oldest+" to "+newest+" · EUR · "+(basis==="unspecified"?"Pricing basis unspecified":basis):"No observations match the selected filters");
  text("count",selected.length);text("locations",new Set(selected.map(r=>String(r.location_id))).size);
  text("minimum",ordered.length?euro(ordered[0].price):"—");text("maximum",ordered.length?euro(ordered.at(-1).price):"—");
  text("min-date",ordered.length?ordered[0].shop+" · "+ordered[0].observed_date:"Within selected filters");
  text("max-date",ordered.length?ordered.at(-1).shop+" · "+ordered.at(-1).observed_date:"Within selected filters");
  chartHover=-1;draw();drawRanges();renderTable();
}
function draw(){
  const canvas=$("chart"),rect=canvas.getBoundingClientRect(),ctx=canvas.getContext("2d");
  if(!rect.width||!rect.height)return;
  const dpr=window.devicePixelRatio||1;canvas.width=Math.round(rect.width*dpr);canvas.height=Math.round(rect.height*dpr);
  ctx.scale(dpr,dpr);const w=rect.width,h=rect.height;
  chartPoints=PriceChart.windowDays(PriceChart.groupDaily(selected),chartDays);
  chartGeometry=null;$("chart-tooltip").hidden=true;
  $("chart-empty").hidden=!!chartPoints.length;
  if(!chartPoints.length){
    text("chart-last","—");text("chart-last-date","Last observed median");text("chart-change","—");$("chart-change").className="chart-change";return;
  }
  const first=chartPoints[0],last=chartPoints.at(-1),delta=last.median-first.median,pct=delta/first.median*100;
  const dayLabel=(time)=>new Intl.DateTimeFormat("en-GB",{day:"numeric",month:"short",year:"numeric",timeZone:"UTC"}).format(new Date(time));
  text("chart-last",euro(last.median));text("chart-last-date",dayLabel(last.time)+" · daily median");
  text("chart-change",chartPoints.length>1?(delta>0?"+":"")+amount(delta)+" EUR ("+(pct>0?"+":"")+pct.toFixed(2)+"%)":"Single observed day");
  $("chart-change").className="chart-change"+(delta>0?" rise":delta<0?" fall":"");
  const pad={left:12,right:82,top:18,bottom:31};
  const values=chartPoints.map(p=>p.median),dates=chartPoints.map(p=>p.time);
  let low=Math.min(...values),high=Math.max(...values);
  const span=Math.max(.2,high-low), step=Math.max(.1,10**Math.floor(Math.log10(span/4)));
  low=Math.max(0,Math.floor((low-span*.12)/step)*step);high=Math.ceil((high+span*.12)/step)*step;
  if(high===low)high=low+step;
  let start=Math.min(...dates),end=Math.max(...dates);
  if(chartDays)start=end-(chartDays-1)*86400000;
  if(start===end){start-=86400000;end+=86400000;}
  const right=w-pad.right,bottom=h-pad.bottom;
  const x=d=>pad.left+(d-start)/(end-start)*(right-pad.left);
  const y=v=>pad.top+(high-v)/(high-low)*(bottom-pad.top);
  const lastY=y(last.median);
  chartGeometry={left:pad.left,right,top:pad.top,bottom,start,end,width:w};
  ctx.font="11px Segoe UI, sans-serif";ctx.fillStyle="#69818b";ctx.strokeStyle="#e6edee";ctx.lineWidth=1;
  for(let i=0;i<=4;i++){
    const v=low+(high-low)*i/4, yy=y(v);
    ctx.beginPath();ctx.moveTo(pad.left,yy);ctx.lineTo(right,yy);ctx.stroke();
    if(Math.abs(yy-lastY)>16){ctx.textAlign="left";ctx.textBaseline="middle";ctx.fillText("€"+v.toFixed(2),right+9,yy);}
  }
  const ticks=w<380?3:5;
  for(let i=0;i<ticks;i++){
    const date=start+(end-start)*i/(ticks-1),xx=x(date);
    ctx.beginPath();ctx.moveTo(xx,pad.top);ctx.lineTo(xx,bottom);ctx.stroke();
    ctx.textAlign=i===0?"left":i===ticks-1?"right":"center";ctx.textBaseline="top";
    ctx.fillText(new Intl.DateTimeFormat("en-GB",{month:"short",day:"numeric",timeZone:"UTC"}).format(new Date(date)),xx,bottom+9);
  }
  const line="#007d78";
  if(chartPoints.length>1){
    ctx.beginPath();ctx.moveTo(x(first.time),bottom);
    for(const p of chartPoints)ctx.lineTo(x(p.time),y(p.median));
    ctx.lineTo(x(last.time),bottom);ctx.closePath();
    const fill=ctx.createLinearGradient(0,pad.top,0,bottom);
    fill.addColorStop(0,"rgba(0,125,120,0.22)");fill.addColorStop(1,"rgba(0,125,120,0.015)");
    ctx.fillStyle=fill;ctx.fill();
    ctx.beginPath();chartPoints.forEach((p,i)=>i?ctx.lineTo(x(p.time),y(p.median)):ctx.moveTo(x(p.time),y(p.median)));
    ctx.strokeStyle=line;ctx.lineWidth=2.3;ctx.lineJoin="round";ctx.lineCap="round";ctx.stroke();
  }
  // Visible points distinguish actual observed dates from visual connecting segments.
  ctx.fillStyle=line;
  for(const p of chartPoints){ctx.beginPath();ctx.arc(x(p.time),y(p.median),2.6,0,Math.PI*2);ctx.fill();}
  ctx.save();ctx.setLineDash([4,4]);ctx.strokeStyle="#007d7899";ctx.lineWidth=1;
  ctx.beginPath();ctx.moveTo(pad.left,lastY);ctx.lineTo(right,lastY);ctx.stroke();ctx.restore();
  ctx.font="600 11px Segoe UI, sans-serif";ctx.fillStyle=line;ctx.fillRect(right+2,lastY-11,pad.right-4,22);
  ctx.fillStyle="#fff";ctx.textAlign="center";ctx.textBaseline="middle";ctx.fillText(euro(last.median),right+pad.right/2,lastY);
  if(chartHover>=0 && chartHover<chartPoints.length){
    const point=chartPoints[chartHover],xx=x(point.time),yy=y(point.median);
    ctx.save();ctx.strokeStyle="#6a858d";ctx.lineWidth=1;ctx.setLineDash([3,4]);
    ctx.beginPath();ctx.moveTo(xx,pad.top);ctx.lineTo(xx,bottom);ctx.moveTo(pad.left,yy);ctx.lineTo(right,yy);ctx.stroke();ctx.restore();
    ctx.beginPath();ctx.arc(xx,yy,5,0,Math.PI*2);ctx.fillStyle=line;ctx.fill();ctx.strokeStyle="#fff";ctx.lineWidth=2;ctx.stroke();
    const tip=$("chart-tooltip");text("tip-date",dayLabel(point.time));text("tip-price",euro(point.median)+" median");
    text("tip-range",point.min===point.max?"Observed: "+euro(point.min):"Range: "+euro(point.min)+" – "+euro(point.max));
    text("tip-count",point.count+" observation"+(point.count===1?"":"s"));tip.hidden=false;
    const tipWidth=tip.offsetWidth,tipHeight=tip.offsetHeight;
    tip.style.left=Math.max(4,Math.min(w-tipWidth-4,xx+12+tipWidth<=right?xx+12:xx-tipWidth-12))+"px";
    tip.style.top=Math.max(4,Math.min(h-tipHeight-4,yy-tipHeight-10))+"px";
  }
}
function drawRanges(){
  const target=$("ranges");target.replaceChildren();
  if(!selected.length){target.append(elem("p","No ranges to display.","empty"));return;}
  const groups=new Map();
  for(const r of selected){if(!groups.has(r.shop))groups.set(r.shop,[]);groups.get(r.shop).push(Number(r.price));}
  const a=Math.min(...selected.map(r=>Number(r.price))),b=Math.max(...selected.map(r=>Number(r.price))),span=b-a||1;
  const items=[...groups].map(([shop,values])=>({shop,min:Math.min(...values),max:Math.max(...values),n:values.length})).sort((x,y)=>y.n-x.n||x.shop.localeCompare(y.shop));
  for(const item of items){
    const row=elem("div",undefined,"range-row"),label=elem("span",item.shop,"retailer");
    label.title=item.shop;
    row.append(label,elem("span",item.min===item.max?euro(item.min):euro(item.min)+" – "+euro(item.max),"values"));
    const track=elem("div",undefined,"track"),bar=elem("span");bar.style.left=Math.min(98,(item.min-a)/span*100)+"%";bar.style.width=Math.max(0,(item.max-item.min)/span*100)+"%";
    track.append(bar);row.append(track,elem("span",item.n+" observation"+(item.n===1?"":"s"),"track-label"));target.append(row);
  }
}
function renderTable(){
  tableRows=[...selected];
  if($("view").value==="latest"){
    const days=new Map();
    for(const r of tableRows){const key=r.location_id+"|"+r.price_basis;if(!days.has(key)||days.get(key)<r.observed_date)days.set(key,r.observed_date);}
    tableRows=tableRows.filter(r=>days.get(r.location_id+"|"+r.price_basis)===r.observed_date);
  }
  const sort=$("sort").value;
  tableRows.sort(sort==="price"?(a,b)=>Number(a.price)-Number(b.price):sort==="shop"?(a,b)=>a.shop.localeCompare(b.shop):(a,b)=>b.observed_date.localeCompare(a.observed_date));
  const maxPage=Math.max(1,Math.ceil(tableRows.length/pageSize));page=Math.min(page,maxPage);
  const start=(page-1)*pageSize,rows=$("rows");rows.replaceChildren();
  for(const r of tableRows.slice(start,start+pageSize)){
    const tr=elem("tr"),store=elem("td",r.shop);
    store.append(elem("small",(r.city||"Unknown")+" · #"+r.location_id));tr.append(store,elem("td",r.observed_date),elem("td",amount(r.price)),elem("td",amount(r.previous_price)));
    const change=r.price_change===""?"—":(Number(r.price_change)>0?"+":"")+amount(r.price_change);
    tr.append(elem("td",change,change==="—"?"":Number(r.price_change)<0?"negative":Number(r.price_change)>0?"positive":""));
    const disc=elem("td");disc.append(elem("span",r.discounted?"Discounted":"Regular","badge"+(r.discounted?" promo":"")));tr.append(disc);
    const comparison=elem("td",r.comparison_status==="ambiguous_price"?"Ambiguous":r.comparison_status==="compared"?"Compared":"Baseline");
    if(r.comparison_date)comparison.append(elem("small",r.comparison_date));tr.append(comparison);rows.append(tr);
  }
  if(!tableRows.length){const tr=elem("tr"),td=elem("td","No recorded prices for this selection.","empty");td.colSpan=7;tr.append(td);rows.append(tr);}
  text("table-count",tableRows.length+" rows · historical observations");
  text("page-info",tableRows.length?(start+1)+"–"+Math.min(start+pageSize,tableRows.length)+" of "+tableRows.length:"0 results");
  $("prev").disabled=page===1;$("next").disabled=page===maxPage;$("download").disabled=!tableRows.length;
}
function download(){
  const headers=["source_id","product_code","name","shop","location_id","city","country","observed_date","price","currency","price_basis","discounted","stock_status","comparison_date","previous_price","price_change","comparison_status","source_updated","retrieved_on","source"];
  const numeric=new Set(["price","previous_price","price_change"]);
  const field=(key,value)=>{let v=String(value??"");if(!numeric.has(key)&&/^[\s]*[=+\-@]|^[\t\r\n]/.test(v))v="'"+v;return '"'+v.replace(/"/g,'""')+'"';};
  const csv=[headers.join(";"),...tableRows.map(r=>headers.map(k=>field(k,r[k])).join(";"))].join("\r\n");
  const url=URL.createObjectURL(new Blob(["\ufeff"+csv],{type:"text/csv;charset=utf-8"}));
  const anchor=elem("a");anchor.href=url;anchor.download="price-observations.csv";anchor.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
$("query-form").addEventListener("submit",e=>{e.preventDefault();load();});
$("refresh").addEventListener("click",load);
for(const id of ["shop","basis","discount"])$(id).addEventListener("change",()=>filter(true));
for(const id of ["view","sort"])$(id).addEventListener("change",()=>{page=1;renderTable();});
$("prev").addEventListener("click",()=>{page--;renderTable();});
$("next").addEventListener("click",()=>{page++;renderTable();});
$("download").addEventListener("click",download);
for(const button of document.querySelectorAll(".chart-controls button")){
  button.addEventListener("click",()=>{
    chartDays=Number(button.dataset.days);chartHover=-1;
    for(const item of document.querySelectorAll(".chart-controls button"))item.setAttribute("aria-pressed",String(item===button));
    draw();
  });
}
$("chart").addEventListener("pointermove",e=>{
  if(!chartGeometry||!chartPoints.length)return;
  const rect=$("chart").getBoundingClientRect(),g=chartGeometry,px=e.clientX-rect.left,py=e.clientY-rect.top;
  const index=(px<g.left||px>g.right||py<g.top||py>g.bottom)?-1:PriceChart.nearestIndex(chartPoints,g.start+(px-g.left)/(g.right-g.left)*(g.end-g.start));
  if(index!==chartHover){chartHover=index;draw();}
});
$("chart").addEventListener("pointerleave",()=>{chartHover=-1;draw();});
$("chart").addEventListener("blur",()=>{chartHover=-1;draw();});
$("chart").addEventListener("keydown",e=>{
  if(!chartPoints.length||!["ArrowLeft","ArrowRight","Escape"].includes(e.key))return;
  e.preventDefault();
  if(e.key==="Escape")chartHover=-1;
  else chartHover=chartHover<0?chartPoints.length-1:Math.max(0,Math.min(chartPoints.length-1,chartHover+(e.key==="ArrowLeft"?-1:1)));
  draw();
});
new ResizeObserver(draw).observe($("chart").parentElement);
load();
