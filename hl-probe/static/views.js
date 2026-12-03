/* 主视图 / 价位筹码 / 调仓 —— 参照原型截图重做 (浅色, SVG 绘制) */
const M={n:50,liq:true,avg:true,cum:true,hold:true,lq:true,w:"1d",only:false};
const WH={"15m":0.25,"1h":1,"4h":4,"1d":24};
const setM=(k,v)=>{M[k]=v;render()};
const sgn=(v,d=2)=>(v>0?"+":v<0?"−":"")+Math.abs(v).toFixed(d)+"%";
const usds=v=>v==null?"—":(v<0?"−":"")+usd(Math.abs(v)).replace("-","");
const ts_=t=>new Date(t).toLocaleTimeString("zh-CN",{hour12:false,timeZone:"Asia/Shanghai",hour:"2-digit",minute:"2-digit"});
const nm=c=>c.replace("xyz:","");
const CIR=["①","②","③","④","⑤","⑥"];
const segN=(key,opts,cur)=>`<span class="seg">${opts.map(([v,l])=>`<button class="${v==cur?"on":""}" onclick="setM('${key}',${typeof v=="string"?`'${v}'`:v})">${l}</button>`).join("")}</span>`;
const chk=(key,label,on)=>`<label class="chk"><input type="checkbox" ${on?"checked":""} onchange="setM('${key}',this.checked)"><span>${label}</span></label>`;
function hero(d){
  const tl=d.all_long_pv,ts=d.all_short_pv,tot=tl+ts||1,cov=d.sample_cov.total;
  return `<div class="hero"><div><div class="hname">${d.coin}<span class="hpx">${px(d.mark)}</span></div>
   <div class="sub">${d.coin}-USD 永续 (HIP-3) · Hyperliquid · 标记价 ${px(d.mark)} · OI ${usd(d.oi_usd)}</div>
   <div class="sub">人群口径: <b>采样 ${d.n_long_all+d.n_short_all} 名</b> (多 ${d.n_long_all} · 空 ${d.n_short_all}), 合计 ${usd(tot)}, 占全市场未平仓 ${N(pct(cov*100,1))} · 候选池 ${d.n_pool.toLocaleString()} 地址已轮询 ${d.n_polled.toLocaleString()}</div></div>
   <div class="hright"><div class="stamp">数据截至 <b>${new Date(d.ts).toLocaleString("zh-CN",{hour12:false,timeZone:"Asia/Shanghai",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit",second:"2-digit"})}</b> UTC+8</div>
   <div class="power"><span class="l n">多 ${usd(tl)}</span><div class="pbar"><i style="width:${tl/tot*100}%;background:var(--long)"></i><i style="width:${ts/tot*100}%;background:var(--short)"></i></div><span class="s n">${usd(ts)} 空</span></div></div></div>`;
}
function keyRows(side,d){
  const S=d[side],isL=side=="long",mk=d.mark,rows=isL?d.long_rows:d.short_rows,R=[];
  if(!S.n)return "";
  const dist=S.avg_entry_dist,under=isL?dist>0:dist<0;
  R.push({k:"avg",lab:"均价",p:S.avg_entry,badge:(dist>0?"▲ ":"▼ ")+Math.abs(dist).toFixed(2)+"%",bc:"gray",t:under?`${dist>0?"涨":"跌"}到这里才回本`:`${dist>0?"涨":"跌"}到这里转亏`});
  R.push({k:"mark",lab:"现价",p:mk,badge:"基准",bc:"amber",t:"距离从这里算起"});
  const nl=S.nearest_liq; if(nl){const idx=rows.findIndex(r=>r.addr==nl.addr);R.push({k:"near",lab:"最近爆仓",p:nl.px,badge:(nl.dist>0?"▲ ":"▼ ")+Math.abs(nl.dist).toFixed(2)+"%",bc:"warn",t:`${idx>=0?"#"+(idx+1)+" ":""}告急 · ${usd(nl.pv)}`})}
  if(S.avg_liq)R.push({k:"liq",lab:"平均爆仓",p:S.avg_liq,badge:(S.avg_liq_dist>0?"▲ ":"▼ ")+Math.abs(S.avg_liq_dist).toFixed(2)+"%",bc:"gray",t:`${S.n-S.liq_unknown_n} 名按持仓额加权`});
  R.sort((a,b)=>b.p-a.p);
  return R.map(r=>`<div class="kr ${r.k}"><span class="klab ${r.k}">${r.lab}</span><span class="kmid"><span class="kpx n">${px(r.p)}</span><span class="ktxt">${r.t}</span></span><span class="kbadge ${r.bc} n">${r.badge}</span></div>`).join("");
}
function sideCard(side,d){
  const S=d[side],isL=side=="long",cls=isL?"l":"s",col=isL?"long":"short",mk=d.mark,rows=isL?d.long_rows:d.short_rows,nm_=isL?"多头":"空头";
  if(!S.n)return `<div class="card sc ${col}"><div class="side">${nm_}</div><div class="empty">无样本</div></div>`;
  const levs=rows.slice(0,S.n).filter(r=>r.lev),lev=levs.length?levs.reduce((a,r)=>a+r.lev*r.pv,0)/levs.reduce((a,r)=>a+r.pv,0):null;
  const bands=["5","10","15","20"].map((k,i)=>{const b=S.bands[k];return `<div class="cum ${b.n?"on":""}"><div class="sub">${isL?"跌":"涨"} ${k}%</div><div class="n"><b>${b.n}</b> 名</div><div class="n sub">${usd(b.pv)}</div></div>`}).join("");
  const fl=Object.entries(S.flows||{}).map(([w,f])=>{const act=f.net_usd>=0?`净加${isL?"多":"空"}`:`净减${isL?"多":"空"}`,dc=(f.net_usd>=0)==isL?"long":"short";
    return `<tr><td class="n">${w}</td><td><i class="dt" style="background:var(--${dc});${f.net_usd>=0?"":"opacity:.45"}"></i>${act}</td><td>${N(f.span_ok?usd(Math.abs(f.net_usd)):"—")}</td><td>${N(f.members)} 名</td></tr>`}).join("");
  return `<div class="card sc ${col}"><div class="sch"><span class="sq" style="background:var(--${col})"></span><b>前 ${S.n} 大${nm_}</b><span class="pill">样本共 ${S.total_in_sample} 个地址</span></div>
  <div class="sub tiny">持仓额加权 · 清算价口径: 账户级(全仓)</div>
  <div class="krs"><div class="khead"><span></span><span>价格</span><span style="text-align:center">距现价</span></div>${keyRows(side,d)}</div>
  <div class="cumrow"><div class="cumlab">累计会爆</div>${bands}</div>
  <div class="stats"><div><span class="sub">持仓额</span><b class="n">${usd(S.pv)}</b></div><div><span class="sub">数量</span><b class="n">${(S.pv/mk).toLocaleString("en-US",{maximumFractionDigits:0})} ${nm(d.coin)}</b></div>
   <div><span class="sub">占全市场</span><b class="n">${pct(S.share_oi*100)}</b></div><div><span class="sub">浮盈亏</span><b class="n ${sc(S.upnl)}">${usds(S.upnl)}</b></div>
   <div><span class="sub">盈亏率</span><b class="n ${sc(S.upnl_pct)}">${sgn(S.upnl_pct)}</b></div><div><span class="sub">加权杠杆</span><b class="n">${lev?lev.toFixed(1)+"x":"未知"}</b></div></div>
  <div class="sub tiny" style="margin:14px 0 6px"><b style="color:var(--ink)">近期动向</b> · 成员合并记录: 加仓记正、减仓记负, 亮行为最近一笔 · 清算价未知/远端 ${S.liq_unknown_n} 个 (${usd(S.liq_unknown_pv)})</div>
  <table class="ft"><tr><th>窗</th><th>动作</th><th>净变动</th><th>有变动成员</th></tr>${fl}</table></div>`;
}
function axisViz(d){
  const L=d.long,S=d.short,mk=d.mark,W=440,H=560,cx=220,top=22,bot=H-46;
  const pts=[mk];[L.avg_entry,S.avg_entry,L.nearest_liq&&L.nearest_liq.px,S.nearest_liq&&S.nearest_liq.px].forEach(p=>p&&pts.push(p));
  let lo=Math.min(...pts),hi=Math.max(...pts);const pad=Math.max((hi-lo)*0.2,mk*0.004);lo-=pad;hi+=pad;
  const Y=p=>top+(hi-p)/(hi-lo)*(bot-top),inr=p=>p>=lo&&p<=hi;
  const step=(()=>{const raw=(hi-lo)/7,m=10**Math.floor(Math.log10(raw)),f=raw/m;return (f<1.5?1:f<3.5?2:f<7.5?5:10)*m})();
  let s=`<svg viewBox="0 0 ${W} ${H}" width="100%" class="axis">`;
  for(let p=Math.ceil(lo/step)*step;p<=hi;p+=step)s+=`<line x1="18" x2="${W-18}" y1="${Y(p)}" y2="${Y(p)}" stroke="#eeece7"/><text x="${cx}" y="${Y(p)+3.5}" text-anchor="middle" class="tk">${px(p)}</text>`;
  const side=(S_,isL)=>{
    const col=isL?"#3d8c7a":"#b4635e",x0=isL?160:244,x1=isL?196:280,lx=isL?150:290,an=isL?"end":"start",edge=isL?30:W-30,tag=isL?"多头":"空头";
    if(!S_.n)return"";
    const e=S_.avg_entry,ye=Y(e),ym=Y(mk);const used=[ye];if(M.liq&&S_.nearest_liq)used.push(Y(S_.nearest_liq.px)+10);if(M.avg&&S_.avg_liq&&inr(S_.avg_liq))used.push(Y(S_.avg_liq));let o=`<rect x="${x0}" y="${Math.min(ye,ym)}" width="${x1-x0}" height="${Math.max(Math.abs(ye-ym),2)}" fill="${col}" opacity=".22"/><rect x="${x0}" y="${Math.min(ye,ym)}" width="${x1-x0}" height="${Math.max(Math.abs(ye-ym),2)}" fill="none" stroke="${col}" stroke-width="1"/>`;
    o+=`<line x1="${edge}" x2="${x1+ (isL?0:0)}" y1="${ye}" y2="${ye}" stroke="${col}" stroke-width="2" transform=""/>`;
    o+=`<text x="${lx}" y="${ye-17}" text-anchor="${an}" style="fill:${col};font-weight:600">${tag}加权均价 ${px(e)}</text><text x="${lx}" y="${ye-5}" text-anchor="${an}">浮盈 ${usds(S_.upnl)}</text>`;
    if(M.liq&&S_.nearest_liq){const nl=S_.nearest_liq,y=Y(nl.px),rows=isL?d.long_rows:d.short_rows,idx=rows.findIndex(r=>r.addr==nl.addr);
      o+=`<line x1="${edge}" x2="${x1}" y1="${y}" y2="${y}" stroke="${col}" stroke-width="1.6" stroke-dasharray="5 4"/><text x="${lx}" y="${y+13}" text-anchor="${an}" style="fill:${col}">最近爆仓 ${idx>=0?"#"+(idx+1)+" ":""}${px(nl.px)}</text><text x="${lx}" y="${y+25}" text-anchor="${an}">距现价 ${sgn(nl.dist)}</text>`}
    if(M.avg&&S_.avg_liq){const p=S_.avg_liq;
      if(inr(p)){const y=Y(p);o+=`<line x1="${edge}" x2="${x1}" y1="${y}" y2="${y}" stroke="${col}" stroke-width="1.4" stroke-dasharray="1.5 3.5"/><text x="${lx}" y="${y-5}" text-anchor="${an}">平均爆仓 ${px(p)} (${sgn(S_.avg_liq_dist,1)})</text>`}
      else{const y=isL?bot+16:top-4+0;o+=`<text x="${isL?22:W-22}" y="${bot+18+(isL?0:14)}" text-anchor="${isL?"start":"end"}" style="fill:${col}">${isL?"↓":"↑"} 平均爆仓 ${px(p)} (${sgn(S_.avg_liq_dist,1)}) 在标尺外</text>`}}
    if(M.cum){[5,10,15,20].forEach(b=>{const p=mk*(1+(isL?-b:b)/100);if(!inr(p))return;const bb=S_.bands[b];if(!bb)return;const y=Y(p);
      o+=`<line x1="${isL?24:x1+8}" x2="${isL?x0-8:W-24}" y1="${y}" y2="${y}" stroke="${col}" stroke-width=".8" stroke-dasharray="2 3" opacity=".6"/><text x="${isL?22:W-22}" y="${y+11}" text-anchor="${isL?"start":"end"}" class="halo" style="font-size:10px">${b}% · ${bb.n}名 ${usd(bb.pv)}</text>`.replace(/<text.*<\/text>/,t=>used.some(u=>y+11>u-20&&y<u+30)?"":t)})}
    return o;};
  s+=side(L,true)+side(S,false);
  s+=`<line x1="18" x2="${W-18}" y1="${Y(mk)}" y2="${Y(mk)}" stroke="#c9962f" stroke-width="1.6"/><rect x="${cx-31}" y="${Y(mk)-10}" width="62" height="20" rx="10" fill="#fbf1d6" stroke="#c9962f"/><text x="${cx}" y="${Y(mk)+4}" text-anchor="middle" style="fill:#7a5a14;font-weight:700;font-size:11.5px">${px(mk)}</text>`;
  return s+"</svg>";
}
function centerViz(d){
  return `<div class="card cv"><div class="vs"><span class="l">■ 多</span> <b>VS</b> <span class="s">空 ■</span></div>
  <div class="chks">${chk("liq","最近爆仓",M.liq)}${chk("avg","平均爆仓",M.avg)}${chk("cum","累计会爆",M.cum)}</div>${axisViz(d)}
  <div class="legend"><span><i class="sw" style="background:rgba(61,140,122,.25);border:1px solid var(--long)"></i><i class="sw" style="background:rgba(180,99,94,.25);border:1px solid var(--short)"></i>均价→现价</span><span><i class="dash"></i>清算价</span><span><i class="sw" style="background:#c9962f;height:2px"></i>现价</span></div></div>`;
}
function memTable(rows,mk,side){return `<table><tr><th>#</th><th>地址</th><th>持仓额</th><th>开仓价</th><th>距现价</th><th>浮盈亏</th><th>爆仓价</th><th>距爆仓</th><th>杠杆</th></tr>`+rows.map((r,i)=>`<tr><td class="n">${i+1}</td><td class="n">${short(r.addr)}</td><td>${N(usd(r.pv))}</td><td>${N(px(r.entry))}</td><td>${N(sgn(r.dist,2))}</td><td>${N(usds(r.upnl),sc(r.upnl))}</td><td>${N(r.liq?px(r.liq):"未知")}</td><td>${N(r.liq_dist!=null?sgn(r.liq_dist,1):"—")}</td><td>${N(r.lev?r.lev+"x":"—")}</td></tr>`).join("")+`</table>`}
function main(d){
  if(d.error)return `<div class="empty">${d.error}</div>`;
  const ctl=`<div class="vctl"><h3>主视图</h3><span class="sub">比较范围</span>${segN("n",[[1,"TOP 1"],[5,"5"],[20,"20"],[50,"50 默认"],[100,"100"]],M.n)}<span class="sub" style="margin-left:6px">N=</span><input class="ni" type="number" min="1" max="500" value="${M.n}" onchange="setM('n',Math.max(1,Math.min(500,+this.value||50)))"><span class="sub" style="margin-left:auto">左右各取前 ${M.n} 大, 按持仓额加权合成</span></div>`;
  return `${hero(d)}${ctl}<div class="mgrid">${sideCard("long",d)}${centerViz(d)}${sideCard("short",d)}</div>
  <div class="sub tiny" style="margin:14px 4px 22px">¹ 清算价是<b>账户级(全仓)</b>口径: 由该地址整个账户的权益与全部仓位共同决定, 不是这一笔仓位单独的清算价。「未知/远端」= 账户权益足以打到价格归零, 或清算价距现价 &gt; 60%; 上游接口未给出的清算价记为未知, 不推算。</div>
  <details class="card dd"><summary><span class="sq" style="background:var(--long)"></span><b>查看全部 ${d.n_long_all} 名多头</b><span class="pill">主视图中 ${M.n} 名</span><span class="sub n" style="margin-left:auto">合计 ${usd(d.all_long_pv)} · 加权均价 ${px(d.long.avg_entry)} · 浮盈 ${usds(d.long.upnl)}</span></summary><div class="scroll">${memTable(d.long_rows,d.mark)}</div></details>
  <details class="card dd" style="margin-top:12px"><summary><span class="sq" style="background:var(--short)"></span><b>查看全部 ${d.n_short_all} 名空头</b><span class="pill">主视图中 ${M.n} 名</span><span class="sub n" style="margin-left:auto">合计 ${usd(d.all_short_pv)} · 加权均价 ${px(d.short.avg_entry)} · 浮盈 ${usds(d.short.upnl)}</span></summary><div class="scroll">${memTable(d.short_rows,d.mark)}</div></details>`;
}
/* ---------- 价位筹码 ---------- */
function chips(D){
  const {m,c}=D; if(c.error)return `<div class="empty">${c.error}</div>`;
  const W=1200,H=660,gl=250,gr=250,top=26,bot=H-36,x0=gl,x1=W-gr,cx=(x0+x1)/2,gap=38,mk=c.mark,w=c.width;
  const all=[...c.long.bins.map(b=>[b.px,b.pv]),...c.short.bins.map(b=>[b.px,b.pv])].sort((a,b)=>a[0]-b[0]),tot=all.reduce((a,x)=>a+x[1],0)||1;
  let acc=0,q1=all[0]?.[0]??mk*.95,q9=all.at(-1)?.[0]??mk*1.05;for(const [p,v] of all){acc+=v;if(acc>=tot*.015){q1=p;break}}acc=0;for(const [p,v] of [...all].reverse()){acc+=v;if(acc>=tot*.015){q9=p;break}}
  let lo=Math.min(q1,mk)-w*2,hi=Math.max(q9,mk)+w*2;[...(c.long.clusters||[]),...(c.short.clusters||[])].forEach(x=>{lo=Math.min(lo,x.lo-w*1.5);hi=Math.max(hi,x.hi+w*1.5)});const Y=p=>top+(hi-p)/(hi-lo)*(bot-top),inr=p=>p>=lo&&p<=hi,rh=Math.max(2,(bot-top)*w/(hi-lo)-1.5);
  const mx=Math.max(...c.long.bins.map(b=>b.pv),...c.short.bins.map(b=>b.pv),...(M.lq?[...c.long.liq_bins,...c.short.liq_bins].map(b=>b.pv):[]),1),LEN=x=>x/mx*(cx-gap-x0-10);
  const step=(()=>{const raw=(hi-lo)/16,m=10**Math.floor(Math.log10(raw)),f=raw/m;return (f<1.5?1:f<3.5?2:f<7.5?5:10)*m})();
  let s=`<svg viewBox="0 0 ${W} ${H}" width="100%">`;
  for(let p=Math.ceil(lo/step)*step;p<=hi;p+=step)s+=`<line x1="${x0}" x2="${x1}" y1="${Y(p)}" y2="${Y(p)}" stroke="#f0eeea"/><text x="${cx}" y="${Y(p)+3.5}" text-anchor="middle" class="tk">${px(p)}</text>`;
  [0.25,0.5,0.75,1].forEach(f=>{const v=mx*f;[[cx-gap-LEN(v)],[cx+gap+LEN(v)]].forEach(([x])=>{s+=`<line x1="${x}" x2="${x}" y1="${top}" y2="${bot}" stroke="#f3f1ed"/><text x="${x}" y="${bot+14}" text-anchor="middle" style="font-size:10px">${usd(v)}</text>`})});
  const bars=(S,isL)=>{const col=isL?"var(--long)":"var(--short)";let o="";const top5=[...S.bins].sort((a,b)=>b.pv-a.pv).slice(0,5).map(b=>b.px);
    if(M.hold)S.bins.forEach(b=>{if(!inr(b.px))return;const l=LEN(b.pv),x=isL?cx-gap-l:cx+gap;o+=`<rect x="${x}" y="${Y(b.px)-rh/2}" width="${l}" height="${rh}" fill="${col}" opacity=".78"><title>${px(b.px)} · ${usd(b.pv)} · ${b.n} 名 · 浮盈亏 ${usds(b.upnl)}</title></rect>`;
      if(top5.includes(b.px))o+=`<text x="${isL?x-4:x+l+4}" y="${Y(b.px)+3.5}" text-anchor="${isL?"end":"start"}" style="font-size:10px">${usds(b.upnl)}</text>`});
    if(M.lq)S.liq_bins.forEach(b=>{if(!inr(b.px))return;const l=LEN(b.pv),xa=isL?cx-gap:cx+gap,xb=isL?cx-gap-l:cx+gap+l;o+=`<line x1="${xa}" x2="${xb}" y1="${Y(b.px)}" y2="${Y(b.px)}" stroke="${isL?"#2b6f5e":"#9a4a45"}" stroke-width="1.4" stroke-dasharray="2.5 2.5"/><line x1="${xb}" x2="${xb}" y1="${Y(b.px)-3}" y2="${Y(b.px)+3}" stroke="${isL?"#2b6f5e":"#9a4a45"}" stroke-width="1.4"><title>清算 ${px(b.px)} · ${usd(b.pv)} · ${b.n} 名</title></line>`});
    return o};
  s+=bars(c.long,true)+bars(c.short,false);
  const cl=[...c.long.clusters.map(x=>({...x,isL:true})),...c.short.clusters.map(x=>({...x,isL:false}))].sort((a,b)=>b.pv-a.pv).slice(0,6).map((x,i)=>({...x,i}));
  [true,false].forEach(isL=>{let items=cl.filter(x=>x.isL==isL).map(x=>({...x,y:(Y(x.lo-w/2)+Y(x.hi+w/2))/2,y1:Y(x.hi+w/2),y2:Y(x.lo-w/2)})).sort((a,b)=>a.y-b.y);
    let last=top+8;items.forEach(it=>{it.ty=Math.max(it.y,last+56);last=it.ty});let lim=bot-6;for(let k=items.length-1;k>=0;k--){items[k].ty=Math.min(items[k].ty,lim);lim=items[k].ty-56}
    items.forEach(it=>{const col=isL?"#3d8c7a":"#b4635e",bx=isL?x0-8:x1+8,d=isL?-1:1,an=isL?"end":"start",tx=bx+d*8;
      s+=`<path d="M${bx-d*5} ${it.y1} H${bx} V${it.y2} H${bx-d*5}" fill="none" stroke="${col}" stroke-width="1.3"/>`;
      if(Math.abs(it.ty-it.y)>2)s+=`<path d="M${bx} ${it.y} L${tx-d*2} ${it.ty}" stroke="${col}" stroke-width=".8" fill="none" opacity=".6"/>`;
      s+=`<text x="${tx}" y="${it.ty-12}" text-anchor="${an}" style="fill:${col};font-weight:700;font-size:12px">${CIR[it.i]} ${isL?"多头簇":"空头簇"} ${it.n} 名 · ${usd(it.pv)}</text><text x="${tx}" y="${it.ty+1}" text-anchor="${an}">均价 ${px(it.px)} · 浮盈亏 ${usds(it.upnl)}</text><text x="${tx}" y="${it.ty+14}" text-anchor="${an}">${it.near!=null?`最近一名离爆仓 ${it.near.toFixed(2)}%`:"清算价未知"}</text>`})});
  s+=`<line x1="${x0}" x2="${x1}" y1="${Y(mk)}" y2="${Y(mk)}" stroke="#c9962f" stroke-width="1.5"/><rect x="${cx-30}" y="${Y(mk)-10}" width="60" height="20" rx="10" fill="#fbf1d6" stroke="#c9962f"/><text x="${cx}" y="${Y(mk)+4}" text-anchor="middle" style="fill:#7a5a14;font-weight:700;font-size:11.5px">${px(mk)}</text>`;
  s+=`<text x="${x0}" y="12">多头成交 (按成本价, 向左)</text><text x="${x1}" y="12" text-anchor="end">空头成交 (向右)</text></svg>`;
  const hd=(S,name,col)=>`<div><div class="side" style="margin:0"><span class="sq" style="background:var(--${col})"></span><b>${name} ${S.n} 名 · 筹码 ${usd(S.total)}</b></div><div class="sub tiny n">加权均价 ${px(m[col].avg_entry)} · 合计浮盈 ${usds(m[col].upnl)}</div></div>`;
  return `${hero(m)}<div class="vctl"><h3>价位筹码</h3><span class="sub">把持仓前 ${c.long.n_all?c.n:c.n} 名按开仓价归集: 每个价位压着多少筹码、多少会爆仓、浮盈还是浮亏</span><span style="margin-left:auto;display:flex;gap:14px">${chk("hold","持仓量(筹码)",M.hold)}${chk("lq","清算强度",M.lq)}</span></div>
  <div class="card"><div class="legend" style="margin:0 0 10px"><span><i class="sw" style="background:var(--long)"></i><i class="sw" style="background:var(--short)"></i>筹码: 开仓价压在该档的持仓额</span><span><i class="dash"></i>清算强度: 清算价落在该档的持仓额</span><span><i class="sw" style="background:#c9962f;height:2px"></i>现价</span><span>[ 括号 = 筹码聚类簇 (前 3 名/侧)</span></div>
  <div class="grid g2" style="margin-bottom:6px">${hd(c.long,"多头","long")}${hd(c.short,"空头","short")}</div>${s}
  <div class="sub tiny n" style="display:flex;justify-content:space-between"><span>清算价未知/远端: 多头 ${c.long.liq_unknown} 个 · ${usd(c.long.liq_unknown_pv)}</span><span>空头 ${c.short.liq_unknown} 个 · ${usd(c.short.liq_unknown_pv)}</span></div></div>`;
}
/* ---------- 调仓足迹 ---------- */
let FPD=null;
function fp(D){
  const {m,f}=D; if(f.error)return `<div class="empty">${f.error}</div>`; FPD=f;
  const W=1200,H=700,top=28,bot=H-34,lx0=44,lx1=548,rx0=652,rx1=1156,cx=600,n=f.bins.length,rh=(bot-top)/n,hi=f.hi,lo=f.lo,Y=p=>top+(hi-p)/(hi-lo)*(bot-top),mk=f.mark;
  const B=f.bins.slice().reverse(),mx=Math.max(...f.bins.flatMap(b=>Object.values(b.cat).map(v=>v.usd)),1),LEN=v=>v/mx*(lx1-lx0-70);
  let s=`<svg viewBox="0 0 ${W} ${H}" width="100%" id="fpsvg">`;
  s+=`<rect x="${lx0}" y="${top}" width="${lx1-lx0}" height="${bot-top}" fill="#fcfbf9" stroke="#efede8"/><rect x="${rx0}" y="${top}" width="${rx1-rx0}" height="${bot-top}" fill="#fcfbf9" stroke="#efede8"/>`;
  s+=`<text x="${(lx0+lx1)/2}" y="14" text-anchor="middle" style="fill:var(--long);font-weight:700;font-size:12px">多方 · 在各价位的进出</text><text x="${(rx0+rx1)/2}" y="14" text-anchor="middle" style="fill:var(--short);font-weight:700;font-size:12px">空方 · 在各价位的进出</text>`;
  const step=(()=>{const raw=(hi-lo)/10,mm=10**Math.floor(Math.log10(raw)),ff=raw/mm;return (ff<1.5?1:ff<3.5?2:ff<7.5?5:10)*mm})();
  for(let p=Math.ceil(lo/step)*step;p<=hi;p+=step)s+=`<line x1="${lx0}" x2="${lx1}" y1="${Y(p)}" y2="${Y(p)}" stroke="#f1efeb"/><line x1="${rx0}" x2="${rx1}" y1="${Y(p)}" y2="${Y(p)}" stroke="#f1efeb"/><text x="${cx}" y="${Y(p)+3.5}" text-anchor="middle" class="tk">${px(p)}</text>`;
  const lab=(x,y,t,an)=>`<text x="${x}" y="${y}" text-anchor="${an}" style="font-size:10px">${t}</text>`;
  f.bins.forEach((b,i)=>{const yc=Y(b.px),h=rh*0.8,y0=yc-h/2,c=b.cat;
    const bar=(v,isL,add)=>{if(v<=0)return"";const l=LEN(v),x=isL?lx1-l:rx0,col=isL?"var(--long)":"var(--short)";
      return `<rect x="${x}" y="${add?y0:y0+h/2}" width="${l}" height="${h/2-0.4}" ${add?`fill="${col}" opacity=".85"`:`fill="${isL?"#e6f1ee":"#f6e9e7"}" stroke="${col}" stroke-width="1"`}/>`+((v>=mx*.4)?lab(isL?x-4:x+l+4,(add?y0+h/2:y0+h)-1,(add?"+":"−")+usd(v),isL?"end":"start"):"")};
    s+=bar(c.long_add.usd,true,true)+bar(c.long_red.usd,true,false)+bar(c.short_add.usd,false,true)+bar(c.short_red.usd,false,false);
    s+=`<rect class="hv" data-i="${i}" x="${lx0}" y="${Y(b.hi)}" width="${rx1-lx0}" height="${rh}" fill="transparent"/>`});
  const A=f.avg;
  [["long",A.long,lx0,lx1,"var(--long)","#3d8c7a","多头"],["short",A.short,rx0,rx1,"var(--short)","#b4635e","空头"]].forEach(([k,a,xa,xb,c,cc,nm_])=>{if(!a)return;
    if(a>=lo&&a<=hi)s+=`<line x1="${xa}" x2="${xb}" y1="${Y(a)}" y2="${Y(a)}" stroke="${cc}" stroke-width="1.4" stroke-dasharray="5 4"/><text x="${xa+6}" y="${Y(a)-4}" style="fill:${cc};font-size:10.5px">↑ 主视图${nm_}加权均价 ${px(a)} · 距现价 ${sgn((a/mk-1)*100)}</text>`;
    else s+=`<text x="${xa+6}" y="${a>hi?top+14:bot-6}" style="fill:${cc};font-size:10.5px">${a>hi?"↑":"↓"} 主视图${nm_}加权均价 ${px(a)} (在标尺外, ${sgn((a/mk-1)*100)})</text>`});
  s+=`<line x1="${lx0}" x2="${rx1}" y1="${Y(mk)}" y2="${Y(mk)}" stroke="#c9962f" stroke-width="1.5"/><rect x="${cx-30}" y="${Y(mk)-10}" width="60" height="20" rx="10" fill="#fbf1d6" stroke="#c9962f"/><text x="${cx}" y="${Y(mk)+4}" text-anchor="middle" style="fill:#7a5a14;font-weight:700;font-size:11.5px">${px(mk)}</text></svg>`;
  const T=f.totals,bs=f.best,bl=(k,l,c)=>bs[k]?`<span class="chipb"><i style="background:var(--${c})"></i>${l} <b class="n">${px(bs[k].lo)}–${px(bs[k].hi)}</b> <span class="n ${c=="long"?"l":"s"}">${usd(bs[k].usd)}</span></span>`:`<span class="chipb sub">${l} —</span>`;
  const short_=f.observed_for_s<f.hours*3600;
  return `${hero(m)}<div class="vctl"><h3>调仓足迹</h3><span class="sub">在哪个价位建仓、在哪个价位出逃 · 每个地址按「两次快照间的成交均价」落桶</span><span style="margin-left:auto;display:flex;gap:14px;align-items:center">${chk("only",`只看主视图成员 (前 ${M.n} 名)`,M.only)}${segN("w",[["15m","15m"],["1h","1h"],["4h","4h"],["1d","1d"]],M.w)}</span></div>
  ${short_?`<div class="banner">数据积累中: 采集器已观测 ${dur(f.observed_for_s)}, 小于所选窗口 ${f.hours>=1?f.hours+" 小时":Math.round(f.hours*60)+" 分钟"}。</div>`:""}
  <div class="card" style="position:relative" id="fpcard"><div class="chiprow"><b>近 ${M.w}</b>${bl("long_add","多加最多","long")}${bl("long_red","多减最多","long")}${bl("short_add","空加最多","short")}${bl("short_red","空减最多","short")}<span class="sub n" style="margin-left:auto">事件 ${f.events} 笔 · 多 +${usd(T.long_add)} −${usd(T.long_red)} · 空 +${usd(T.short_add)} −${usd(T.short_red)}</span></div>
  ${s}<div class="legend"><span><i class="sw" style="background:var(--long)"></i>多方 加/开</span><span><i class="sw" style="background:#e6f1ee;border:1px solid var(--long)"></i>多方 减/平</span><span><i class="sw" style="background:var(--short)"></i>空方 加/开</span><span><i class="sw" style="background:#f6e9e7;border:1px solid var(--short)"></i>空方 减/平</span><span><i class="sw" style="background:#c9962f;height:2px"></i>现价</span><span><i class="dash"></i>主视图成员加权均价</span><span class="sub">桶宽 ${px((f.hi-f.lo)/f.bins.length)} · 悬停查看该价位明细</span></div><div id="fptip" class="tip" style="display:none"></div></div>`;
}
function fpHover(e){
  const tip=document.getElementById("fptip"),r=e.target.closest&&e.target.closest(".hv"); if(!tip||!FPD)return;
  if(!r){tip.style.display="none";return}
  const b=FPD.bins[+r.dataset.i],c=b.cat,card=document.getElementById("fpcard").getBoundingClientRect(),net=c.long_add.usd-c.long_red.usd+c.short_add.usd-c.short_red.usd;
  const row=(col,l,v)=>v.usd>0?`<div class="tr"><i class="dt" style="background:var(--${col})"></i>${l}<span class="n">${usd(v.usd)}</span><span class="sub n">${v.n} 名</span></div>`:"";
  const tops=b.top.map(t=>`<div class="tr"><i class="dt" style="background:var(--${t.side=="long"?"long":"short"});${t.kind=="add"?"":"opacity:.4"}"></i>${t.rank?"#"+t.rank+" ":short(t.addr)+" "}${t.kind=="add"?(t.side=="long"?"加多":"加空"):(t.side=="long"?"减多":"减空")} <span class="sub n">@${px(t.px)}</span><span class="n">${usd(t.usd)}</span></div>`).join("");
  tip.innerHTML=`<div class="th"><b class="n">${px(b.lo)}–${px(b.hi)}</b><span>合计流量 <b class="n">${usd(c.long_add.usd+c.long_red.usd+c.short_add.usd+c.short_red.usd)}</b></span></div>${row("long","多方 加仓",c.long_add)}${row("long","多方 减仓",c.long_red)}${row("short","空方 加仓",c.short_add)}${row("short","空方 减仓",c.short_red)}${tops?`<div class="sub tiny" style="margin:8px 0 4px">该价位最大的几笔</div>${tops}`:`<div class="sub tiny">该价位无调仓</div>`}`;
  tip.style.display="block";let x=e.clientX-card.left+16,y=e.clientY-card.top+12;if(x>card.width-300)x-=330;tip.style.left=x+"px";tip.style.top=y+"px";
}
document.addEventListener("mousemove",fpHover);
