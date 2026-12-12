import {useEffect, useRef, useState} from "react";
import {createChart, ColorType, LineStyle, type AutoscaleInfo, type Time, type UTCTimestamp} from "lightweight-charts";
import {attachRange,priorRange,type RangeBox} from "./rangeBreakBox";
import type {Trade} from "./RangeBreakPage";
import {apiFetch} from "./api";

type Result={bars:[number,number,number,number,number][];older:boolean};
const stamp=(ms:number)=>new Date(ms).toLocaleString("fa-IR",{timeZone:"Asia/Tehran",month:"short",day:"numeric",hour:"2-digit",minute:"2-digit"});
const price=(v:number)=>v.toLocaleString("en-US",{maximumFractionDigits:10});

export function PositionChart({trade,portfolio,tf,ema,close}:{trade:Trade;portfolio:string;tf:number;ema:boolean;close:()=>void}){
  const host=useRef<HTMLDivElement>(null);
  const [latest,setLatest]=useState(false);
  const [error,setError]=useState(false);
  const [range,setRange]=useState<RangeBox>(null);
  const [snapshot,setSnapshot]=useState<Result>();
  const {symbol,side,entry_time,entry,sl,tp}=trade;
  const long=side==="LONG";
  const levels=[["ورود",entry,"#66baff"],["حد ضرر",sl,"#ff7084"],["هدف",tp,"#33d5a5"]] as const;
  const query=new URLSearchParams({symbol,side,portfolio,entry_time:String(entry_time),ema:String(ema),latest:String(latest)}).toString();
  useEffect(()=>{
    const node=host.current!;
    node.scrollIntoView?.({behavior:"smooth",block:"nearest"});
    setRange(null);setSnapshot(undefined);setError(false);
    const chart=createChart(node,{
      autoSize:true,layout:{background:{type:ColorType.Solid,color:"#0c1421"},textColor:"#aebfd7"},
      grid:{vertLines:{color:"#172436"},horzLines:{color:"#1e2b3f"}},
      timeScale:{timeVisible:true,secondsVisible:false,rightOffset:5,tickMarkFormatter:(t:Time)=>stamp(Number(t)*1000)},
      localization:{timeFormatter:(t:Time)=>stamp(Number(t)*1000)},
      rightPriceScale:{scaleMargins:{top:.14,bottom:.14}}
    });
    const series=chart.addCandlestickSeries({
      upColor:"#2ccdb0",downColor:"#f5617e",wickUpColor:"#2ccdb0",wickDownColor:"#f5617e",borderVisible:false,
      priceFormat:{type:"custom",formatter:price,minMove:1e-10},
      autoscaleInfoProvider:(original:()=>AutoscaleInfo|null)=>{
        const info=original();
        if(info?.priceRange){
          info.priceRange.minValue=Math.min(info.priceRange.minValue,sl,tp,entry);
          info.priceRange.maxValue=Math.max(info.priceRange.maxValue,sl,tp,entry);
        }
        return info;
      }
    });
    let box:RangeBox=null;
    attachRange(chart,series,()=>box);
    levels.forEach(([,value,color],i)=>series.createPriceLine({price:value,color,lineWidth:2,lineStyle:i?LineStyle.Dashed:LineStyle.Solid,title:["Entry","SL","TP"][i]}));
    let active=true,first=true,timer:number;
    async function update(){
      try{
        const result:Result=await apiFetch("/api/gui/rangebreak/chart?"+query);
        if(!active)return;
        const bars=result.bars.map(([t,open,high,low,close])=>({time:t/1000 as UTCTimestamp,open,high,low,close}));
        const index=bars.findIndex(b=>b.time*1000===entry_time);
        box=priorRange(bars,index,tf,long,sl);
        setRange(box);
        series.setData(bars);
        series.setMarkers(index<0?[]:[
          ...(box?[{time:bars[index-1].time,position:long?"aboveBar" as const:"belowBar" as const,shape:"circle" as const,color:"#fbbf24",text:"Break"}]:[]),
          {time:bars[index].time,position:long?"belowBar":"aboveBar",shape:long?"arrowUp":"arrowDown",color:"#79c5ff",text:side}
        ]);
        if(first){
          chart.timeScale().setVisibleLogicalRange({from:Math.max(0,Math.min(index<0?Infinity:index-28,bars.length-90)),to:bars.length+5});
          first=false;
        }
        setSnapshot(result);setError(false);
      }catch{if(active)setError(true);}
      finally{if(active)timer=window.setTimeout(update,60000);}
    }
    void update();
    return ()=>{active=false;window.clearTimeout(timer);chart.remove();};
  },[query]);
  return <section className="rb-detail">
    <div className="rb-controls"><b dir="ltr">{symbol} · {tf/60}H</b><strong className={long?"rb-gain":"rb-loss"}>{side}</strong>
      <span className={trade.net>=0?"rb-gain":"rb-loss"} dir="ltr">{trade.net.toFixed(2)} USDT</span>
      <button onClick={close}>بستن نمودار</button></div>
    <div className="rb-levels">{levels.map(([label,value,color])=><div key={label}>{label}<b style={{color}} dir="ltr">{price(value)}</b></div>)}</div>
    {range?<div className="rb-controls" style={{color:"#fbbf24"}}>
      <strong>▧ رنج ۲۲ کندلی قبل از شکست</strong>
      <span>سقف <bdi>{price(range.high)}</bdi></span>
      <span>کف <bdi>{price(range.low)}</bdi></span>
    </div>:snapshot&&!error&&snapshot.bars.some(b=>b[0]===entry_time)&&<small>رنج ورود با کندل‌های موجود قابل تأیید نیست.</small>}
    <div ref={host} dir="ltr" className="rb-canvas"/>
    {error?<p role="alert">به‌روزرسانی نمودار ممکن نشد. وضعیت پوزیشن و مرکز داده را بررسی کن.</p>:!snapshot?<p>در حال دریافت کندل‌ها…</p>:!snapshot.bars.some(b=>b[0]===entry_time)&&<p>کندل ورود در این بازه موجود نیست.</p>}
    <div className="rb-controls"><small>ورود به وقت تهران · {stamp(entry_time)}</small>
      {snapshot?.older&&<button onClick={()=>setLatest(!latest)}>{latest?"نمای ورود":"آخرین کندل‌ها"}</button>}
      <a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">TradingView Lightweight Charts™</a></div>
  </section>;
}
