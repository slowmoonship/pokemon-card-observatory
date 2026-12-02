export const posterOptions = [
  ["species","Species comparison","物种比较"],["family","Eevee family registry","伊布家族名录"],
  ["recovery","Direct cash recovery","直接现金回收"],["lifecycle","NFT cycle timeline","NFT 循环时间线"],
  ["daily","Observed daily activity","已观察每日活动"],["price","Opening price comparison","开包金额比较"],
  ["finding","Cohort finding","样本发现"],
];

export function poster(model, category, ratio, locale) {
  const zh = locale === "zh";
  const t=(english,chinese)=>zh?chinese:english;
  const title = posterOptions.find(item=>item[0]===category)[zh?2:1];
  const canvas=document.createElement("canvas");
  const [width,height]=ratio==="16:9"?[1600,900]:[1080,1350];
  canvas.width=width;
  canvas.height=height;
  const ctx=canvas.getContext("2d");
  const pad=width*.075;
  const write=(label,x,y,size,color="#faf5ff",weight=600,max=width-2*pad)=>{
    ctx.font=`${weight} ${size}px "Segoe UI", "Noto Sans CJK SC", sans-serif`;
    ctx.fillStyle=color;
    ctx.fillText(String(label),x,y,max);
  };
  ctx.fillStyle="#211637";ctx.fillRect(0,0,width,height);
  ctx.fillStyle="#372259";ctx.fillRect(pad*.56,pad*2.9,width-pad*1.12,height-pad*4.1);
  ctx.strokeStyle="#b48cf0";ctx.lineWidth=2;ctx.strokeRect(pad*.56,pad*2.9,width-pad*1.12,height-pad*4.1);
  const accent="#f2cf80", soft="#d8c4f6";
  write("SLOWMOONSHIP  /  POKÉMON CARD OBSERVATORY",pad,pad,25,accent,750);
  write(title,pad,pad*2.14,width*.067);
  const life = model.card_lifecycle_metrics, registry = model.species_market_metrics.registry;
  const direct=life.cycles.filter(r=>r.payment.funding==="direct");
  const money=(a)=>Number(a/1e6).toLocaleString("en-US",{maximumFractionDigits:2});
  let rows=[], subtitle="";
  const reference=["species","family"].includes(category);
  if(category==="species"){
    const keys=["ordinary","legendary","mythical"];
    rows=keys.map((k,i)=>[t(["Ordinary","Legendary","Mythical"][i],["普通","传说","幻之"][i]),registry.filter(r=>r.group===k).length]);
    subtitle=t("Focus species by group · registry counts","重点物种分组 · 名录数量");
  } else if(category==="family"){
    rows=registry.filter(r=>r.eevee_family).map(r=>[`#${r.id}  ${t(r.en,r.zh)}`,1]);
    subtitle=t("Eevee family members in the focus registry","研究名录涵盖的伊布家族物种");
  } else if(category==="recovery"){
    rows=direct.slice(-8).map((r,i)=>[t("Sample ","样本 ")+(Math.max(0,direct.length-8)+i+1),Math.round(100*r.buyback.atoms/r.payment.atoms),"%"]);
    subtitle=t(`Buyback payout / direct payment before fees · ${rows.length} of ${direct.length} samples`,`回购实付／直接入金，扣费前 · 展示 ${direct.length} 笔中的 ${rows.length} 笔`);
  } else if(category==="lifecycle"){
    rows=life.cycles.slice(-8).map((r,i)=>[`#${Math.max(0,life.cycles.length-8)+i+1} · ${new Date(r.award.timestamp*1000).toISOString().slice(11,19)}`,r.buyback.timestamp-r.award.timestamp,t(" sec"," 秒")]);
    subtitle=t(`From award to buyback · one NFT · latest ${rows.length} of ${life.cycles.length} · UTC`,`单枚 NFT 发卡至回购 · ${life.cycles.length} 轮中的最近 ${rows.length} 轮 · UTC`);
  } else if(category==="daily"){
    rows=model.daily_market_metrics.slice(-8).map(r=>[r.date,r.cycles]);
    subtitle=t(`Matched awards · latest ${rows.length} observed UTC days · one NFT`,`单枚 NFT 的已配对发卡 · 有观测的最近 ${rows.length} 个 UTC 日`);
  } else if(category==="price"){
    rows=model.machine_metrics.map(r=>[money(r.price_atoms)+" USDC",r.cycles]);
    subtitle=t("Matched rounds by observed opening payment","按已观察开包入金统计的配对循环");
  } else {
    rows=[[t("Opening payments","开包入金"),life.paid_atoms/1e6," USDC"],[t("Buyback payouts","回购实付"),life.recovered_atoms/1e6," USDC"]];
    subtitle=t(`${life.cycles.length} matched cycles · gross amounts include routed funding`,`${life.cycles.length} 轮配对 · 入金总额包含中转入金`);
  }
  const top=pad*3.42, bottom=height-pad*1.55;
  write(subtitle,pad,top,Math.min(30,width*.029),soft);
  const content=bottom-top-45;
  const line=Math.min(content/Math.max(rows.length,1),148);
  const firstRow=top+(content-line*rows.length)*.46;
  const max=Math.max(1,...rows.map(r=>r[1]));
  rows.forEach(([label,value,unit=""],i)=>{
    const y=firstRow+line*(i+.8);
    const left=pad+width*.30;
    const length=width*.38;
    write(label,pad,y,Math.min(31,line*.48),"#fff",650,width*.28);
    ctx.fillStyle="#5b417c";ctx.fillRect(left,y-line*.23,length,Math.min(16,line*.22));
    ctx.fillStyle=i%2?accent:"#c197ff";ctx.fillRect(left,y-line*.23,length*value/max,Math.min(16,line*.22));
    write(value+unit,left+length+width*.018,y,Math.min(29,line*.48),"#fff",700,width*.16);
  });
  const window = model.data_status;
  const time = reference ? t("Static registry · PokéAPI","静态名录 · PokéAPI") :
    `${window.observed_from.slice(0,16).replace("T"," ")} → ${window.recent_valid_data_time.slice(0,16).replace("T"," ")} UTC`;
  const foot=t("Source: finalized Solana · one observed mint","来源：Solana 已定稿 · 单枚观测 mint");
  write(time,pad,height-pad*.94,26,soft);
  write(reference?t("Source: PokéAPI · curated research scope","来源：PokéAPI · 重点研究名录"):foot,pad,height-pad*.44,26,soft);
  return canvas.toDataURL("image/png");
}
