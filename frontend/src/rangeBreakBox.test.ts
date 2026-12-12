import {it,expect} from "vitest";
import {priorRange} from "./rangeBreakBox";
const bars=Array.from({length:26},(_,i)=>({time:i*3600,high:110,low:90,close:100}));
bars[22]={time:22*3600,high:150,low:50,close:105};
bars[23]={time:23*3600,high:123,low:100,close:120};
it("anchors the original 22 bars and ignores the skipped and later candles",()=>{
  expect(priorRange(bars,24,60,true,90)).toEqual({start:0,end:21*3600,high:110,low:90});
});
it("checks short break and ignores wick-only breaks",()=>{
  const short=bars.map((b,i)=>i===23?{...b,low:70,close:80}:b);
  expect(priorRange(short,24,60,false,110)?.low).toBe(90);
  short[23].close=90;
  expect(priorRange(short,24,60,false,110)).toBeNull();
});
it("suppresses incomplete or inconsistent ranges",()=>{
  expect(priorRange(bars,23,60,true,90)).toBeNull();
  expect(priorRange(bars,24,60,true,89)).toBeNull();
  expect(priorRange(bars,24,120,true,90)).toBeNull();
});
