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
  {const PIN=["xyz:SP500","xyz:XYZ100","xyz:GOLD","xyz:CL"];const r=c=>{const i=PIN.indexOf(c.coin);return i<0?99:i};coins=[...coins].sort((a,b)=>r(a)-r(b));}
  $("#coin").innerHTML=coins.map(c=>`<option value="${c.coin}">${c.coin.replace("xyz:","")} · ${usd(c.oi_usd)}</option>`).join("");
  const q=new URLSearchParams(location.search); if(q.get("coin"))$("#coin").value=q.get("coin"); if(q.get("n"))$("#topn").value=q.get("n");
  if(q.get("tab"))tab=q.get("tab");
  document.querySelectorAll("#tabs button").forEach(b=>{b.classList.toggle("on",b.dataset.t==tab);b.onclick=()=>{tab=b.dataset.t;document.querySelectorAll("#tabs button").forEach(x=>x.classList.toggle("on",x===b));render()}});
  $("#coin").onchange=$("#topn").onchange=render; render(); setInterval(render,30000);
}
async function render(){
  const coin=$("#coin").value, n=$("#topn").value;
  $("#coin").style.display=["opt","cov"].includes(tab)?"none":""; $("#topn").style.display="none";
  let h=""; try{
    if(tab=="main")h=main(await get(`/api/main?coin=${coin}&n=${M.n}`));
    else if(tab=="chips"){const [m,c]=await Promise.all([get(`/api/main?coin=${coin}&n=50`),get(`/api/chips2?coin=${coin}&n=200`)]);h=chips({m,c})}
    else if(tab=="fp"){const [m,f]=await Promise.all([get(`/api/main?coin=${coin}&n=50`),get(`/api/footprint2?coin=${coin}&hours=${WH[M.w]}&members_n=${M.only?M.n:0}`)]);h=fp({m,f})}
    else if(tab=="opt"){const q=`window=${O.w}&exch=${O.ex}`,qc=`ccy=${O.ccy}&exch=${O.ex}&expiry=${O.exp}`;
      const [meta,rk,bl,oi,ov]=await Promise.all([get(`/api/opt/meta`),get(`/api/opt/rank?${q}`),get(`/api/opt/blocks?${q}&min_usd=${O.min}`),get(`/api/opt/oi?${qc}&window=${O.w}`),get(`/api/opt/overlay?${qc}`)]);
      if(!meta.underlyings.find(u=>u.ccy==O.ccy)&&meta.underlyings.length){O.ccy=meta.underlyings[0].ccy}
      h=opt({meta,rk,bl,oi,ov})}
    else h=cov(await get(`/api/coverage`));
  }catch(e){h=`<div class="empty">加载失败: ${e}</div>`}
  V.innerHTML=h; $("#stamp").textContent=new Date().toLocaleTimeString("zh-CN",{hour12:false})+" 更新";
}
/* ---------- 加密期权 (Deribit + OKX) ---------- */
const O={w:"1h",ex:"all",ccy:"BTC",exp:"default",min:50000};
const seg=(key,opts,cur)=>`<span class="seg">${opts.map(([v,l])=>`<button class="${v==cur?"on":""}" onclick="setO('${key}','${v}')">${l}</button>`).join("")}</span>`;
function setO(k,v){O[k]=v; if(k=="ccy")O.exp="default"; render()}
const tfmt=t=>new Date(t).toLocaleString("zh-CN",{hour12:false,timeZone:"Asia/Shanghai",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",second:"2-digit"});
const exTag=e=>`<span class="pill ${e=="OKX"?"okx":"drb"}">${e}</span>`;
const vol=(v,ccy)=>v==null?"—":(v>=100?Math.round(v).toLocaleString("en-US"):v.toFixed(v>=1?2:3))+(ccy?" "+ccy:"");
function rankCard(title,cls,rows,mode){
  const mx=Math.max(...rows.map(r=>Math.abs(r.net)),1);
  const head=mode=="und"?"<th>标的</th><th>净权利金</th><th></th><th>Call Prem 净</th><th>Put Prem 净</th><th>成交权利金</th><th>笔数</th>":"<th>合约</th><th>净权利金</th><th></th><th>主动买</th><th>主动卖</th><th>成交量</th><th>笔数</th>";
  const body=rows.map(r=>{const bar=`<td style="width:90px"><div class="bar"><i style="width:${Math.abs(r.net)/mx*100}%;background:var(--${r.net>=0?"long":"short"})"></i></div></td>`;
    return mode=="und"?`<tr><td><b>${r.ccy}</b></td><td>${N(usd(r.net),sc(r.net))}</td>${bar}<td>${N(usd(r.call_net),sc(r.call_net))}</td><td>${N(usd(r.put_net),sc(r.put_net))}</td><td>${N(usd(r.gross))}</td><td>${N(r.n)}</td></tr>`
    :`<tr><td class="n">${exTag(r.exch)} ${r.instrument.replace(/^(BTC|ETH|SOL|HYPE|XAU)-(USD(_UM)?-)?/,"$1-")}</td><td>${N(usd(r.net),sc(r.net))}</td>${bar}<td>${N(usd(r.call_buy+r.put_buy))}</td><td>${N(usd(r.call_sell+r.put_sell))}</td><td>${N(vol(r.vol,r.ccy))}</td><td>${N(r.n)}</td></tr>`}).join("");
  return `<div class="card"><div class="side"><span class="dot" style="background:var(--${cls=="l"?"long":"short"})"></span>${title}</div>${rows.length?`<table><tr>${head}</tr>${body}</table>`:'<div class="empty" style="padding:24px">该窗口内无此方向</div>'}</div>`;
}
function strikeChart(o,opt={}){
  const st=o.strikes; if(!st.length||!o.spot)return `<div class="empty">暂无 OI 快照</div>`;
  const W=1200,H=260,pl=56,pr=16,mid=130; const spot=o.spot;
  let lo=spot*(opt.lo||0.7),hi=spot*(opt.hi||1.3);
  if(!opt.fixed){const tot=st.reduce((a,x)=>a+x.call_usd+x.put_usd,0);let acc=0,qlo=st[0].strike,qhi=st.at(-1).strike;for(const x of st){acc+=x.call_usd+x.put_usd;if(acc>=tot*0.02){qlo=x.strike;break}}acc=0;for(const x of [...st].reverse()){acc+=x.call_usd+x.put_usd;if(acc>=tot*0.02){qhi=x.strike;break}}
    lo=Math.min(qlo,spot,o.max_pain||spot)*0.97;hi=Math.max(qhi,spot,o.max_pain||spot)*1.03}
  const vis=st.filter(x=>x.strike>=lo&&x.strike<=hi),mx=Math.max(...vis.map(x=>Math.max(x.call_usd,x.put_usd)),1);
  const X=p=>pl+(p-lo)/(hi-lo)*(W-pl-pr),hy=v=>v/mx*(mid-26);
  let bw=Math.max(3,Math.min(26,(W-pl-pr)/Math.max(vis.length,1)*0.62));
  let s=`<svg viewBox="0 0 ${W} ${H}" width="100%"><line x1="${pl}" x2="${W-pr}" y1="${mid}" y2="${mid}" stroke="#d9d6cf"/>`;
  [1,.5].forEach(f=>{[-1,1].forEach(sg=>{const y=mid-sg*hy(mx*f);s+=`<line x1="${pl}" x2="${W-pr}" y1="${y}" y2="${y}" stroke="#f0eeea"/><text x="${pl-6}" y="${y+4}" text-anchor="end">${usd(mx*f)}</text>`})});
  vis.forEach(x=>{const cx=X(x.strike);s+=`<rect x="${cx-bw/2}" y="${mid-hy(x.call_usd)}" width="${bw}" height="${hy(x.call_usd)}" fill="var(--long)" opacity=".85"><title>${px(x.strike)} Call OI ${usd(x.call_usd)}</title></rect><rect x="${cx-bw/2}" y="${mid}" width="${bw}" height="${hy(x.put_usd)}" fill="var(--short)" opacity=".85"><title>${px(x.strike)} Put OI ${usd(x.put_usd)}</title></rect>`});
  const vl=(p,c,l,dash,row)=>`<line x1="${X(p)}" x2="${X(p)}" y1="14" y2="${H-26}" stroke="${c}" stroke-width="1.4" ${dash?`stroke-dasharray="${dash}"`:""}/><text x="${X(p)+4}" y="${12+row*12}" style="fill:${c}">${l} ${px(p)}</text>`;
  s+=vl(spot,"#1d2024","现价","",0); if(o.max_pain)s+=vl(o.max_pain,"#8a6d2f","Max Pain","5 4",1);
  const n=6;for(let i=0;i<=n;i++){const p=lo+(hi-lo)*i/n;s+=`<text x="${X(p)}" y="${H-8}" text-anchor="middle">${px(p)}</text>`}
  return s+"</svg>";
}
function overlayChart(d){
  const o=d.opt,W=1200,pl=56,pr=16,lo=d.lo,hi=d.hi,X=p=>pl+(p-lo)/(hi-lo)*(W-pl-pr),pan=[{t:"期权 OI (按行权价)",h:110},{t:"HL 大户 开仓价分布",h:110},{t:"HL 大户 清算价分布",h:110}];
  const top=18,gap=14,H=top+pan.length*(110+gap)+16;let s=`<svg viewBox="0 0 ${W} ${H}" width="100%">`;
  const bwH=(W-pl-pr)/d.nb*0.8;
  const draw=(i,up,dn,wd,cu,cd,fn)=>{const y0=top+i*(110+gap),m=y0+55;s+=`<rect x="${pl}" y="${y0}" width="${W-pl-pr}" height="110" fill="#fcfbf9" stroke="#efede8"/><line x1="${pl}" x2="${W-pr}" y1="${m}" y2="${m}" stroke="#d9d6cf"/><text x="${pl+6}" y="${y0+12}">${pan[i].t}</text>`;
    const mx=Math.max(...up.map(x=>x[1]),...dn.map(x=>x[1]),1);
    up.forEach(([p,v])=>{if(p>=lo&&p<=hi&&v>0){const h=v/mx*46;s+=`<rect x="${X(p)-wd/2}" y="${m-h}" width="${wd}" height="${h}" fill="var(--${cu})" opacity=".85"><title>${px(p)} ${fn(v)}</title></rect>`}});
    dn.forEach(([p,v])=>{if(p>=lo&&p<=hi&&v>0){const h=v/mx*46;s+=`<rect x="${X(p)-wd/2}" y="${m}" width="${wd}" height="${h}" fill="var(--${cd})" opacity=".85"><title>${px(p)} ${fn(v)}</title></rect>`}});
    s+=`<text x="${pl-6}" y="${m-34}" text-anchor="end">${fn(mx)}</text>`};
  draw(0,o.strikes.map(x=>[x.strike,x.call_usd]),o.strikes.map(x=>[x.strike,x.put_usd]),Math.max(3,bwH*0.7),"long","short",usd);
  const ctr=i=>d.lo+(i+.5)*d.w, H1=d.hist;
  draw(1,H1.long_entry.map((v,i)=>[ctr(i),v]),H1.short_entry.map((v,i)=>[ctr(i),v]),bwH,"long","short",usd);
  draw(2,H1.long_liq.map((v,i)=>[ctr(i),v]),H1.short_liq.map((v,i)=>[ctr(i),v]),bwH,"long","short",usd);
  const vl=(p,c,l,dash,row)=>p&&p>=lo&&p<=hi?`<line x1="${X(p)}" x2="${X(p)}" y1="${top-4}" y2="${H-16}" stroke="${c}" stroke-width="1.3" stroke-dasharray="${dash}"/><text x="${X(p)+3}" y="${H-4-row*0}" style="fill:${c}" text-anchor="${row?"start":"end"}">${l}</text>`:"";
  const A=d.avg; let L="";
  L+=vl(o.spot,"#1d2024","现价 "+px(o.spot),"",0);
  if(o.max_pain)L+=vl(o.max_pain,"#8a6d2f","Max Pain "+px(o.max_pain),"5 4",1);
  L+=vl(A.long.entry,"#3d8c7a","多头均价 "+px(A.long.entry),"3 3",1)+vl(A.short.entry,"#b4635e","空头均价 "+px(A.short.entry),"3 3",0);
  L+=vl(A.long.liq,"#3d8c7a","多头均清算 "+px(A.long.liq),"1 3",0)+vl(A.short.liq,"#b4635e","空头均清算 "+px(A.short.liq),"1 3",1);
  for(let i=0;i<=6;i++){const p=lo+(hi-lo)*i/6;s+=`<text x="${X(p)}" y="${top-6}" text-anchor="middle" style="opacity:.8">${px(p)}</text>`}
  return s+L+"</svg>";
}
function opt(D){
  const {meta,rk,bl,oi,ov}=D, t=rk.total, W_={ "15m":"15 分钟","1h":"1 小时","4h":"4 小时","1d":"1 天"}[O.w];
  const ccys=meta.underlyings.map(u=>[u.ccy,u.ccy]);
  const ctl=`<div class="bar-ctl"><span class="sub">窗口</span>${seg("w",[["15m","15m"],["1h","1h"],["4h","4h"],["1d","1d"]],O.w)}<span class="sub" style="margin-left:18px">来源</span>${seg("ex",[["all","全部"],["Deribit","Deribit"],["OKX","OKX"]],O.ex)}</div>`;
  const srcs=meta.sources.map(s=>`${s.exch} ${N(s.n.toLocaleString())} 笔 (最早 ${tfmt(s.first).slice(0,11)})`).join(" · ");
  const bn=`<div class="banner">来源: Deribit + OKX 公共成交 (已采集 ${srcs})。方向 = 主动方(taker); 净权利金 = 主动买入权利金 − 主动卖出权利金, 正值 = 净流入(买方付出更多权利金), 负值 = 净流出。Bybit / Binance 对本机地区封锁、Hyperliquid 无期权产品, 暂未接入; 美股期权暂不接入。</div>`;
  const kp=`<div class="grid g4">${kpi(`${W_}净权利金`,N(usd(t.net),sc(t.net)),"买入 − 卖出, 全部标的")}${kpi("Call Prem 净",N(usd(t.call_net),sc(t.call_net)),`买 ${usd(t.call_buy)} / 卖 ${usd(t.call_sell)}`)}${kpi("Put Prem 净",N(usd(t.put_net),sc(t.put_net)),`买 ${usd(t.put_buy)} / 卖 ${usd(t.put_sell)}`)}${kpi("成交权利金 / 笔数",N(usd(t.gross)),`${t.n.toLocaleString()} 笔 · 方向偏向 ${usd(t.bias)} (买Call+卖Put − 买Put−卖Call)`)}</div>`;
  const bt=bl.rows.map(r=>`<tr><td class="n">${tfmt(r.ts)}</td><td>${exTag(r.exch)}</td><td class="n" style="text-align:left">${r.instrument}</td><td>${r.kind=="C"?"Call":"Put"}</td><td>${N(r.direction=="buy"?"主动买":"主动卖",r.direction=="buy"?"l":"s")}</td><td>${N(vol(r.amount,r.ccy))}</td><td>${N(usd(r.premium_usd))}</td><td>${N(r.iv?r.iv.toFixed(1)+"%":"—")}</td><td>${r.blk&1?'<span class="pill">Block</span>':""}${r.blk&2?'<span class="pill">组合</span>':""}</td></tr>`).join("");
  const sel=`<div class="bar-ctl"><span class="sub">标的</span>${seg("ccy",ccys,O.ccy)}<span class="sub" style="margin-left:18px">到期</span><select onchange="setO('exp',this.value)">${[["default","主力到期(自动)"],["all","全部到期"],...oi.expiries.filter(e=>e.dte>-0.5).map(e=>[e.expiry,`${e.expiry} · ${usd(e.oi_usd)}`])].map(([v,l])=>`<option value="${v}" ${v==(O.exp)?"selected":""}>${l}</option>`).join("")}</select> <span class="sub" style="margin-left:12px">当前: ${oi.expiry=="all"?"全部":oi.expiry}</span></div>`;
  const et=oi.expiries.filter(e=>e.dte>-0.5).slice(0,14).map(e=>`<tr class="${e.expiry==oi.expiry?"hl":""}" onclick="setO('exp','${e.expiry}')" style="cursor:pointer"><td class="n">${e.expiry}</td><td>${N(e.dte.toFixed(1)+" 天")}</td><td>${N(usd(e.oi_usd))}</td><td>${N(e.pc==null?"—":e.pc.toFixed(2))}</td><td>${N(e.max_pain?px(e.max_pain):"—")}</td><td>${N(e.max_pain&&oi.spot?pct((e.max_pain/oi.spot-1)*100,1,true):"—")}</td></tr>`).join("");
  const ovBlock=ov.available?`<div class="grid g4" style="margin-bottom:16px">${kpi("HL 多头 均开仓价",N(px(ov.avg.long.entry),"l"),`持仓 ${usd(ov.avg.long.pv)} · 均清算 ${px(ov.avg.long.liq)}`)}${kpi("HL 空头 均开仓价",N(px(ov.avg.short.entry),"s"),`持仓 ${usd(ov.avg.short.pv)} · 均清算 ${px(ov.avg.short.liq)}`)}${kpi("期权 Max Pain",N(oi.max_pain?px(oi.max_pain):"—"),oi.expiry=="all"?"选定单一到期后显示":"到期 "+oi.expiry)}${kpi("HL 采样仓位",N(ov.n_pos),`${ov.hl_coin} · ${ov.source}`)}</div><div class="card">${overlayChart(ov)}<div class="sub" style="font-size:12px;margin-top:6px">三个面板共用同一价格轴(±40% 现价)。绿 = Call / 多头, 红 = Put / 空头; 竖线: 实线 = 现价, 棕虚线 = Max Pain, 绿/红虚线 = HL 多/空 加权开仓均价, 点线 = 加权清算均价(距现价 ≤60% 才计入)。HL 数据为排行榜价值前 ${1000} 账户的采样, 非全市场。</div></div>`
    :`<div class="card empty">${O.ccy} 暂无 HL 大户仓位采样(主市场采样器每轮约 22 分钟扫完前 1000 个账户; 或该标的在 HL 无永续)</div>`;
  const ccyHL=meta.underlyings.find(u=>u.ccy==O.ccy);
  return `${ctl}${bn}${kp}
  <h2>净权利金双端榜 · 按标的 · ${W_}</h2><div class="grid g2">${rankCard("净流入 (主动买方更多)","l",rk.und.inflow,"und")}${rankCard("净流出 (主动卖方更多)","s",rk.und.outflow,"und")}</div>
  <h2>净权利金双端榜 · 按合约 · ${W_}</h2><div class="grid g2">${rankCard("净流入合约","l",rk.contract.inflow,"ct")}${rankCard("净流出合约","s",rk.contract.outflow,"ct")}</div>
  <h2>大额 / 大宗成交流</h2><div class="bar-ctl"><span class="sub">单笔权利金 ≥</span>${seg("min",[[25000,"$25K"],[50000,"$50K"],[100000,"$100K"],[250000,"$250K"]],O.min)}<span class="sub" style="margin-left:12px">窗口 ${W_} · 含交易所标记的 Block / 组合成交</span></div>
  <div class="card scroll" style="max-height:420px">${bt?`<table><tr><th>时间(北京)</th><th>来源</th><th style="text-align:left">合约</th><th>类型</th><th>方向(taker)</th><th>数量</th><th>权利金</th><th>IV</th><th>标记</th></tr>${bt}</table>`:'<div class="empty">该窗口内无超过阈值的成交</div>'}</div>
  <h2>持仓量分布 · Max Pain · Put/Call</h2>${sel}
  <div class="grid g4" style="margin-bottom:16px">${kpi("现价 (指数)",N(px(oi.spot)),"来源 "+(O.ex=="all"?"Deribit/OKX":O.ex))}${kpi("Max Pain",N(oi.max_pain?px(oi.max_pain):"—"),oi.max_pain&&oi.spot?pct((oi.max_pain/oi.spot-1)*100,1,true)+" 距现价":"选定单一到期后显示")}${kpi("P/C 比 (持仓量)",N(oi.pc_oi==null?"—":oi.pc_oi.toFixed(2)),`Put ${usd(oi.put_usd)} / Call ${usd(oi.call_usd)} (USD)`)}${kpi(`P/C 比 (${W_}成交)`,N(oi.pc_vol==null?"—":oi.pc_vol.toFixed(2)),`权利金口径 ${oi.pc_prem==null?"—":oi.pc_prem.toFixed(2)}`)}</div>
  <div class="grid" style="grid-template-columns:2.3fr 1fr"><div class="card">${strikeChart(oi)}<div class="sub" style="font-size:12px">按行权价的未平仓合约(USD 名义 = 张数×标的价); 绿 = Call, 红 = Put。OI 快照时间 ${oi.oi_ts?tfmt(oi.oi_ts):"—"}, 每 5 分钟刷新。</div></div>
  <div class="card scroll" style="max-height:330px"><table><tr><th>到期</th><th>剩余</th><th>OI</th><th>P/C</th><th>Max Pain</th><th>距现价</th></tr>${et}</table></div></div>
  <h2>期权关键价位 × HL 大户成本 / 清算价</h2>${ovBlock}`;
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
