const $=s=>document.querySelector(s), V=$("#view");
let tab="main", coins=[];
const usd=v=>{if(v==null||isNaN(v))return"—";const a=Math.abs(v),s=v<0?"-":"";return a>=1e9?s+"$"+(a/1e9).toFixed(2)+"B":a>=1e6?s+"$"+(a/1e6).toFixed(2)+"M":a>=1e3?s+"$"+(a/1e3).toFixed(1)+"K":s+"$"+a.toFixed(0)};
const pct=(v,d=1,sign=false)=>v==null?"—":(sign&&v>0?"+":"")+v.toFixed(d)+"%";
const px=v=>v==null?"—":v>=1000?v.toLocaleString("en-US",{maximumFractionDigits:1}):v>=1?v.toFixed(2):v.toPrecision(3);
const dur=s=>s>=3600?(s/3600).toFixed(1)+" 小时":s>=60?Math.round(s/60)+" 分钟":Math.round(s)+" 秒";
const sc=v=>v>0?"l":v<0?"s":"";
const short=a=>a.slice(0,6)+"…"+a.slice(-4);
const N=(t,c="")=>`<span class="n ${c}">${t}</span>`;
const get=async u=>(await fetch(u)).json();
const kpi=(l,v,n="")=>`<div class="card kpi"><div class="lab">${l}</div><div class="val">${v}</div><div class="note">${n}</div></div>`;

async function init(){
  coins=await get("/api/coins");
  $("#coin").innerHTML=coins.map(c=>`<option value="${c.coin}">${c.coin.replace("xyz:","")} · ${usd(c.oi_usd)}</option>`).join("");
  const q=new URLSearchParams(location.search); if(q.get("coin"))$("#coin").value=q.get("coin"); if(q.get("n"))$("#topn").value=q.get("n");
  if(q.get("tab"))tab=q.get("tab");
  document.querySelectorAll("#tabs button").forEach(b=>{b.classList.toggle("on",b.dataset.t==tab);b.onclick=()=>{tab=b.dataset.t;document.querySelectorAll("#tabs button").forEach(x=>x.classList.toggle("on",x===b));render()}});
  $("#coin").onchange=$("#topn").onchange=render; render(); setInterval(render,30000);
}
async function render(){
  const coin=$("#coin").value, n=$("#topn").value;
  $("#coin").style.display=["opt","cov"].includes(tab)?"none":""; $("#topn").style.display=["main","chips"].includes(tab)?"":"none";
  let h=""; try{
    if(tab=="main")h=main(await get(`/api/main?coin=${coin}&n=${n}`));
    else if(tab=="chips")h=chips(await get(`/api/chips?coin=${coin}&n=${n}`));
    else if(tab=="fp")h=fp(await get(`/api/footprint?coin=${coin}&hours=24`));
    else if(tab=="opt")h=opt(await get(`/api/options?hours=24`));
    else h=cov(await get(`/api/coverage`));
  }catch(e){h=`<div class="empty">加载失败: ${e}</div>`}
  V.innerHTML=h; $("#stamp").textContent=new Date().toLocaleTimeString("zh-CN",{hour12:false})+" 更新";
}
/* ---------- 主视图 ---------- */
function sideCard(name,cls,d,mk){
  const nl=d.nearest_liq, b=d.bands;
  return `<div class="card"><div class="side"><span class="dot" style="background:var(--${cls=="l"?"long":"short"})"></span>${name} · 前 ${d.n} 名 <span class="pill">样本共 ${d.total_in_sample} 个地址</span></div>
  <div class="kv">
   <div>持仓价值</div><div>${N(usd(d.pv))} <span class="sub">占单边总量 ${N(pct(d.share_oi*100))}</span></div>
   <div>加权开仓均价</div><div>${N(px(d.avg_entry))} <span class="sub">${N(pct(d.avg_entry_dist,2,true),sc(name=="多头"?-d.avg_entry_dist:d.avg_entry_dist))} 距现价</span></div>
   <div>浮动盈亏</div><div>${N(usd(d.upnl),sc(d.upnl))} <span class="sub">${N(pct(d.upnl_pct,2,true))}</span></div>
   <div>最近清算价</div><div>${nl?`${N(px(nl.px))} <span class="sub">${N(pct(nl.dist,2,true))} · ${usd(nl.pv)} · ${short(nl.addr)}</span>`:"—"}</div>
   <div>加权平均清算价</div><div>${d.avg_liq?`${N(px(d.avg_liq))} <span class="sub">${N(pct(d.avg_liq_dist,1,true))}</span>`:"—"}</div>
   <div>清算价未知/远端</div><div>${N(d.liq_unknown_n)} 个 · ${N(usd(d.liq_unknown_pv))}</div>
   <div>累计清算(价格逆向)</div><div>${["5","10","15","20"].map(k=>`<span class="sub">${k}%</span> ${N(usd(b[k].pv))}`).join(" &nbsp; ")}</div>
  </div></div>`;
}
function flowTable(name,d){
  const rows=["15m","1h","4h","1d"].map(k=>{const f=d.flows[k];
    return `<tr><td>${k}</td><td>${f.span_ok?N(usd(f.net_usd),sc(f.net_usd)):'<span class="sub">数据积累中</span>'}</td><td>${N(usd(f.add_usd))}</td><td>${N(usd(f.reduce_usd))}</td><td>${N(f.members)}</td></tr>`}).join("");
  return `<div class="card"><div class="side">${name} 净增减</div><table><tr><th>窗口</th><th>净增减</th><th>加仓</th><th>减仓</th><th>变动成员</th></tr>${rows}</table></div>`;
}
function posTable(rows,mk){
  return `<div class="scroll"><table><tr><th>地址</th><th>持仓价值</th><th>开仓均价</th><th>浮盈亏</th><th>清算价</th><th>距离</th><th>杠杆</th></tr>`+rows.map(r=>
   `<tr><td class="n">${short(r.addr)}</td><td>${N(usd(r.pv))}</td><td>${N(px(r.entry))}</td><td>${N(usd(r.upnl),sc(r.upnl))}</td><td>${r.liq!=null&&r.liq_dist!=null&&Math.abs(r.liq_dist)<=60?N(px(r.liq)):'<span class="sub">—</span>'}</td><td>${r.liq_dist!=null&&Math.abs(r.liq_dist)<=60?N(pct(r.liq_dist,1,true)):'<span class="sub">—</span>'}</td><td>${N(r.lev+"x")} <span class="sub">${r.lev_type=="cross"?"全仓":"逐仓"}</span></td></tr>`).join("")+`</table></div>`;
}
function main(d){
  if(d.error)return `<div class="empty">${d.error}</div>`;
  const c=d.sample_cov;
  return `<div class="banner">已采样 ${N(d.n_polled)} / 候选 ${N(d.n_pool)} 个地址; 样本覆盖(OI 按多+空双边口径, 单边总量 = OI/2): 多 ${N(pct(c.long*100,0))} · 空 ${N(pct(c.short*100,0))} · 合计 ${N(pct(c.total*100,0))}。以下数据均为样本口径, 非全市场; 已观测 ${dur(d.observed_for_s)}, 15m–1d 增减需对应时长的快照才可信。</div>
  <div class="grid g4">${kpi("标的",d.coin.replace("xyz:",""),"HIP-3 xyz")}${kpi("标记价",px(d.mark),"预言机 "+px(d.oracle))}${kpi("未平仓 OI",usd(d.oi_usd),"官方值 · 双边(多+空)")}${kpi("样本地址",d.long.total_in_sample+d.short.total_in_sample,"多 "+d.long.total_in_sample+" · 空 "+d.short.total_in_sample)}</div>
  <h2>多空概览</h2><div class="grid g2">${sideCard("多头","l",d.long,d.mark)}${sideCard("空头","s",d.short,d.mark)}</div>
  <h2>净增减</h2><div class="grid g2">${flowTable("多头",d.long)}${flowTable("空头",d.short)}</div>
  <h2>持仓排行</h2><div class="grid g2"><div class="card"><div class="side l">多头</div>${posTable(d.long_rows,d.mark)}</div><div class="card"><div class="side s">空头</div>${posTable(d.short_rows,d.mark)}</div></div>`;
}
/* ---------- 蝶形图 ---------- */
function butterfly(rows,mk,opt){ // rows:[{px,l:[...],s:[...]}] 每侧多段(实/浅)
  if(!rows.length)return `<div class="empty">暂无数据</div>`;
  rows=[...rows].sort((a,b)=>b.px-a.px);
  const W=760,rh=16,pad=34,mid=W/2,half=mid-90,mx=Math.max(...rows.map(r=>Math.max(r.l.reduce((a,b)=>a+b,0),r.s.reduce((a,b)=>a+b,0))))||1;
  const H=rows.length*rh+pad; let o=`<svg viewBox="0 0 ${W} ${H}" width="100%">`;
  const lc=["var(--long)","#a9cfc5"],sc2=["var(--short)","#e2bcb8"];
  let near=0,bd=1e18; rows.forEach((r,i)=>{const d=Math.abs(r.px-mk);if(d<bd){bd=d;near=i}});
  o+=`<text x="${mid-60}" y="12" text-anchor="end">${opt.lt}</text><text x="${mid+60}" y="12">${opt.rt}</text>`;
  rows.forEach((r,i)=>{const y=pad+i*rh;
    if(i==near)o+=`<rect x="0" y="${y-1}" width="${W}" height="${rh}" fill="#f1efe9"/>`;
    let x=mid-44; r.l.forEach((v,k)=>{const w=v/mx*half;x-=w;o+=`<rect x="${x}" y="${y+2}" width="${Math.max(w,0)}" height="${rh-5}" fill="${lc[k]}" rx="1"/>`});
    x=mid+44; r.s.forEach((v,k)=>{const w=v/mx*half;o+=`<rect x="${x}" y="${y+2}" width="${Math.max(w,0)}" height="${rh-5}" fill="${sc2[k]}" rx="1"/>`;x+=w});
    o+=`<text x="${mid}" y="${y+rh-4}" text-anchor="middle" ${i==near?'style="fill:var(--ink);font-weight:600"':""}>${px(r.px)}</text>`;});
  return o+`</svg><div class="sub" style="font-size:12px;margin-top:6px">灰底行为最接近标记价 ${px(mk)} 的价位${opt.note||""}</div>`;
}
function merge(a,b,ka,kb){const m={};(a||[]).forEach(x=>{(m[x.px.toFixed(6)]??={px:x.px,l:[0,0],s:[0,0]}).l=ka(x)});(b||[]).forEach(x=>{(m[x.px.toFixed(6)]??={px:x.px,l:[0,0],s:[0,0]}).s=kb(x)});return Object.values(m)}
function clusterTable(cl,name,cls){return `<div class="card"><div class="side ${cls}">${name}成本集中区</div><table><tr><th>中心价</th><th>区间</th><th>价值</th><th>占比</th><th>距现价</th><th>浮盈亏</th></tr>`+cl.map(c=>`<tr><td>${N(px(c.px))}</td><td>${N(px(c.lo)+"–"+px(c.hi))}</td><td>${N(usd(c.pv))}</td><td>${N(pct(c.share,0))}</td><td>${N(pct(c.dist,1,true))}</td><td>${N(usd(c.upnl),sc(c.upnl))}</td></tr>`).join("")+`</table></div>`}
function chips(d){
  if(d.error)return `<div class="empty">${d.error}</div>`;
  const e=merge(d.long.bins,d.short.bins,x=>[x.pv,0],x=>[x.pv,0]);
  const lq=merge(d.long.liq_bins,d.short.liq_bins,x=>[x.pv,0],x=>[x.pv,0]);
  return `<div class="banner">价位桶宽 = 标记价 × 0.5% (${px(d.width)}); 仅统计前 ${d.long.n}/${d.short.n} 名持仓; 清算价距现价超过 60% 的计入“远端”不画出。</div>
  <h2>开仓成本分布</h2><div class="card">${butterfly(e,d.mark,{lt:"多头 持仓价值 ←",rt:"→ 空头 持仓价值"})}</div>
  <h2>清算强度</h2><div class="card">${butterfly(lq,d.mark,{lt:"多头清算 ←",rt:"→ 空头清算"})}</div>
  <h2>筹码集中区</h2><div class="grid g2">${clusterTable(d.long.clusters,"多头","l")}${clusterTable(d.short.clusters,"空头","s")}</div>`;
}
function fp(d){
  if(d.error)return `<div class="empty">${d.error}</div>`;
  const t=d.totals, rows=d.bins.map(b=>({px:b.px,l:[b.long_add,b.long_red],s:[b.short_add,b.short_red]}));
  const short_=d.observed_for_s<d.hours*3600;
  return `${short_?`<div class="banner">数据积累中: 采集器已观测 ${dur(d.observed_for_s)}, 目标窗口 ${d.hours} 小时。足迹由相邻两次快照的仓位差(成交均价定价, 价位桶宽 = 标记价 × 0.1%)得出, 窗口越长越完整。</div>`:""}
  <div class="grid g4">${kpi("多头加仓",usd(t.long_add),"")}${kpi("多头减仓",usd(t.long_red),"")}${kpi("空头加仓",usd(t.short_add),"")}${kpi("空头减仓",usd(t.short_red),`事件 ${d.events} · 有成交价 ${d.events_with_fill_px}`)}</div>
  <h2>近 ${d.hours} 小时 分价位调仓</h2><div class="card">${butterfly(rows,d.mark,{lt:"多头 加仓(深) 减仓(浅) ←",rt:"→ 空头 加仓(深) 减仓(浅)",note:"; 价格取该地址两次快照间自身成交均价"})}</div>`;
}
function opt(d){
  const mxn=Math.max(...d.underlyings.map(u=>Math.abs(u.net)),1);
  const rows=d.underlyings.slice(0,12).map(u=>{const w=Math.abs(u.net)/mxn*100,c=u.net>=0?"long":"short";
    return `<tr><td>${u.und}</td><td>${N(usd(u.call_buy))}</td><td>${N(usd(u.call_sell))}</td><td>${N(usd(u.put_buy))}</td><td>${N(usd(u.put_sell))}</td><td>${N(usd(u.net),sc(u.net))}</td><td style="width:140px"><div class="bar"><i style="width:${w}%;background:var(--${c})"></i></div></td><td>${N(u.n)}</td></tr>`}).join("");
  const il=(l,c)=>`<div class="card"><div class="side ${c}">${c=="l"?"偏多":"偏空"}净权利金最大合约</div><table><tr><th>合约</th><th>净权利金</th><th>总权利金</th><th>笔数</th></tr>`+l.map(x=>`<tr><td class="n">${x.instrument}</td><td>${N(usd(x.net),sc(x.net))}</td><td>${N(usd(x.gross))}</td><td>${N(x.n)}</td></tr>`).join("")+`</table></div>`;
  return `<div class="banner">Deribit 公共成交 · 近 ${d.window_h} 小时 ${N(d.n_trades)} 笔; 方向 = 主动方(taker)。偏多 = 买 Call + 卖 Put, 偏空 = 买 Put + 卖 Call; 权利金按成交时指数价折美元。</div>
  <h2>标的净权利金</h2><div class="card"><table><tr><th>标的</th><th>买 Call</th><th>卖 Call</th><th>买 Put</th><th>卖 Put</th><th>净权利金</th><th></th><th>笔数</th></tr>${rows}</table></div>
  <h2>合约榜</h2><div class="grid g2">${il(d.bull,"l")}${il(d.bear,"s")}</div>`;
}
function lineChart(series,H=150){
  const W=640,pad=36,all=series.flatMap(s=>s.v); if(!all.length)return`<div class="empty">暂无</div>`;
  const t0=Math.min(...series.flatMap(s=>s.t)),t1=Math.max(...series.flatMap(s=>s.t))||t0+1,mx=Math.max(...all,1);
  const X=t=>pad+(t-t0)/Math.max(t1-t0,1)*(W-pad-8),Y=v=>H-18-v/mx*(H-30);
  let o=`<svg viewBox="0 0 ${W} ${H}" width="100%">`;
  [0,.5,1].forEach(f=>{const y=Y(mx*f);o+=`<line x1="${pad}" x2="${W-8}" y1="${y}" y2="${y}" stroke="#ebe9e4"/><text x="${pad-6}" y="${y+4}" text-anchor="end">${Math.round(mx*f*100)}%</text>`});
  series.forEach(s=>{o+=`<polyline fill="none" stroke="${s.c}" stroke-width="1.8" points="${s.t.map((t,i)=>X(t)+","+Y(s.v[i])).join(" ")}"/>`});
  const tf=t=>new Date(t).toLocaleTimeString("zh-CN",{hour12:false,hour:"2-digit",minute:"2-digit"});
  return o+`<text x="${pad}" y="${H-3}">${tf(t0)}</text><text x="${W-8}" y="${H-3}" text-anchor="end">${tf(t1)}</text></svg>`;
}
function cov(d){
  const o=d.oi_test, hs=d.history;
  const hc=Object.entries(hs).map(([k,v])=>`<div class="card"><div class="side">${k.replace("xyz:","")} 覆盖率</div>${lineChart([{t:v.map(x=>x.ts),v:v.map(x=>x.long),c:"#3d8c7a"},{t:v.map(x=>x.ts),v:v.map(x=>x.short),c:"#b4635e"},{t:v.map(x=>x.ts),v:v.map(x=>x.total),c:"#2f3b4c"}])}<div class="sub" style="font-size:12px">绿 = 多头(÷OI/2), 红 = 空头(÷OI/2), 深色 = 合计(÷OI) · 最新 ${v.length?`多 ${pct(v.at(-1).long*100,0)} / 空 ${pct(v.at(-1).short*100,0)} / 合计 ${pct(v.at(-1).total*100,0)}`:"—"}</div></div>`).join("");
  const per=[...d.per_coin].sort((a,b)=>Math.max(b.long,b.short)-Math.max(a.long,a.short)).slice(0,25);
  return `<div class="banner">口径: 合计覆盖率 = 已采样多空持仓价值之和 ÷ openInterest×标记价。检验结论: 110 个标的无一出现单边样本 > OI 的 50%, 且大量标的空头样本/OI 紧贴 43–48%, 说明 openInterest 为双边(多+空)口径, 每侧总量 ≈ OI/2; 随覆盖率上升该检验会越来越严格。</div>
  <div class="grid g4">${kpi("候选地址",d.addrs.toLocaleString(),"已采样 "+d.polled.toLocaleString())}${kpi("xyz 持仓人",d.holders.toLocaleString(),"已发现")}${kpi("单边最大 样本/OI(上限应为 50%)",pct(o.max_side_over_oi*100,1),`${o.n_coins} 个 OI≥$200K 的标的`)}${kpi("多+空 最大 样本/OI",pct(o.max_sum_over_oi*100,1),`单边>50%: ${o.n_side_gt_half} · 合计>100%: ${o.n_sum_gt_one}`)}</div>
  <h2>覆盖率走势</h2><div class="grid g2">${hc||'<div class="card empty">采集器每 5 分钟写入一次, 暂无历史</div>'}</div>
  <h2>各标的样本占比 (前 25)</h2><div class="card"><table><tr><th>标的</th><th>OI</th><th>多头样本/OI</th><th>空头样本/OI</th><th>合计(覆盖率)</th></tr>${per.map(p=>`<tr><td>${p.coin.replace("xyz:","")}</td><td>${N(usd(p.oi_usd))}</td><td>${N(pct(p.long*100,1),"l")}</td><td>${N(pct(p.short*100,1),"s")}</td><td>${N(pct((p.long+p.short)*100,1))}</td></tr>`).join("")}</table></div>
  <h2>地址来源</h2><div class="card"><table><tr><th>来源</th><th>地址数</th><th>已采样</th><th>xyz 持仓人</th></tr>${d.sources.map(s=>`<tr><td>${s.src}</td><td>${N(s.n.toLocaleString())}</td><td>${N(s.polled.toLocaleString())}</td><td>${N(s.holders.toLocaleString())}</td></tr>`).join("")}</table></div>`;
}
init();
