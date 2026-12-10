import { chromium } from "playwright";
import { createServer } from "vite";
import { writeFile, rm } from "node:fs/promises";
import assert from "node:assert/strict";
const fixture="trendline-pro-smoke.html";
const module="trendline-pro-smoke.tsx";
let browser,server;
try {
  await writeFile(fixture,'<!doctype html><html><body style="margin:0;background:#131722"><div id="root"></div><script type="module" src="/trendline-pro-smoke.tsx"></script></body></html>');
  await writeFile(module,`import React from "react";import {createRoot} from "react-dom/client";import {TrendlineProChart} from "./src/TrendlineProChart";import {TrendlinePage} from "./src/TrendlinePage";import "./src/trendline.css";
  const H=3600000,T=1700000000000-1700000000000%H;
  const candles=Array.from({length:336},(_,i)=>{const c=100+i*.04+Math.sin(i/9);return [T+i*H,c-.1,c+.5,c-.5,c]});
  const zone={line:[[T+30*H,101],[T+150*H,106]],half_width:.4,atr:1,angle:25,span:120,score:85,kind:"LOW",confirmed:true,clusters:[{first:T+30*H,last:T+30*H,raw:1,reaction_atr:3}],last_touch:T+150*H};
  createRoot(document.getElementById("root")).render(location.search.includes("history")?<div style={{width:950}}><TrendlinePage/></div>:<div className="tl" style={{width:950}}><TrendlineProChart symbol="TEST" report={{candles,zones:{LOW:zone},chart_breakouts:[{time:T+320*H,first_close:T+319*H,side:"SHORT",zone}]}}/></div>);`);
  server=await createServer({server:{host:"127.0.0.1",port:4178,strictPort:true},logLevel:"error"});
  await server.listen();
  browser=await chromium.launch({headless:true});
  const page=await browser.newPage({viewport:{width:1100,height:850}});
  const errors=[];page.on("pageerror",e=>errors.push(String(e)));
  await page.goto("http://127.0.0.1:4178/"+fixture);
  await page.locator(".tl-pro-chart canvas").first().waitFor();
  await page.getByRole("button",{name:"7D",exact:true}).click();
  await page.getByRole("button",{name:"اندازه‌گیری",exact:true}).click();
  const bounds=await page.locator(".tl-pro-chart").boundingBox();assert(bounds);
  await page.mouse.click(bounds.x+120,bounds.y+140);
  await page.locator('[data-selection="started"]').waitFor();
  await page.mouse.move(bounds.x+300,bounds.y+200);
  await page.mouse.click(bounds.x+300,bounds.y+200);
  await page.locator('[data-selection="complete"]').waitFor();
  await page.locator(".tl-measure-result").waitFor();
  const content=await page.locator(".tl-measure-result").innerText();assert(content.includes("فاصله کندلی"));
  await page.getByRole("button",{name:"رسم ترندلاین",exact:true}).click();
  await page.mouse.click(bounds.x+150,bounds.y+150);
  await page.locator('[data-selection="started"]').waitFor();
  await page.mouse.click(bounds.x+330,bounds.y+200);
  await page.locator('[data-selection="idle"]').waitFor();
  await page.waitForFunction(()=>JSON.parse(localStorage.getItem("tradeonbu:tl-draw:TEST")??"[]").length===1);
  await page.getByRole("button",{name:"پاک کردن خطوط دستی و اندازه‌گیری",exact:true}).click();
  await page.waitForFunction(()=>JSON.parse(localStorage.getItem("tradeonbu:tl-draw:TEST")??"[]").length===0);
  assert.equal(await page.locator(".tl-pro-error").count(),0);
  assert.deepEqual(errors,[]);
  console.log("PASS: real Chromium chart, ruler, drawing and clearing");

  // Exercise the real page, progressive API pagination and actual canvas
  // viewport, with a narrow chart like the dashboard's split view.
  const H=3600000,T=1700000000000-1700000000000%H;
  const full=Array.from({length:2160},(_,i)=>{const c=100+i*.01+Math.sin(i/9);return [T+i*H,c-.1,c+.5,c-.5,c]});
  let releaseBackfill;const gate=new Promise(resolve=>{releaseBackfill=resolve;});
  let requests=0;
  await page.route(/\/api\/gui\/trendline(?:\/history)?(?:\?|$)/,async route=>{
    const url=new URL(route.request().url());
    if(url.pathname.endsWith("/history")){
      requests++;await gate;
      const before=Number(url.searchParams.get("before"));
      const candles=full.filter(b=>b[0]<before).slice(-200);
      await route.fulfill({json:{candles,has_more:!!candles.length&&candles[0][0]>full[0][0]}});
    }else{
      await route.fulfill({json:{ready:true,checked:Date.now()/1000,history_bars:720,candles:full.slice(-720),markets:[{symbol:"BTCUSDT",group:"crypto",stage:"scanning",mark:121,series:[120,121]}],account:{equity:1000,free:1000,reserved:0,positions:0,balance:1000},zones:{HIGH:null,LOW:null},closed:[]}});
    }
  });
  await page.goto("http://127.0.0.1:4178/"+fixture+"?history=1");
  await page.getByRole("button",{name:"چارت حرفه‌ای · TradingView",exact:true}).click();
  await page.locator('[data-loaded-bars="720"][data-visible-bars="720"]').waitFor();
  await page.getByRole("button",{name:"90D",exact:true}).click();
  releaseBackfill();
  await page.locator('[data-loaded-bars="2160"][data-visible-bars="2160"]').waitFor();
  assert.equal(requests,8);
  await page.getByRole("button",{name:"30D",exact:true}).click();
  await page.locator('[data-loaded-bars="2160"][data-visible-bars="720"]').waitFor();
  await page.getByRole("button",{name:"90D",exact:true}).click();
  await page.locator('[data-loaded-bars="2160"][data-visible-bars="2160"]').waitFor();
  await page.getByRole("button",{name:"نمای عریض ⛶",exact:true}).click();
  await page.locator('[data-loaded-bars="2160"][data-visible-bars="2160"]').waitFor();
  assert.equal(await page.locator(".tl-pro-error").count(),0);
  assert.deepEqual(errors,[]);
  console.log("PASS: 720-to-2160 progressive backfill, 90D and 30D ranges, narrow/wide chart");
} finally {
  await browser?.close();await server?.close();await rm(fixture,{force:true});await rm(module,{force:true});
}
