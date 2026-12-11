import { describe,it,expect } from "vitest";
import { chartVisibleRange,DEFAULT_CHART_BARS,mergeChartCandles,type Bar } from "./trendlineChartModel";
const hour=3600000;
const bars:Bar[]=Array.from({length:2160},(_,i)=>[i*hour,100,101,99,100]);
describe("trendline five-day viewport",()=>{
  it("defaults to 120 hourly candles even after 90-day backfill",()=>{
    expect(chartVisibleRange(bars.slice(-200),DEFAULT_CHART_BARS)).toEqual({from:79.5,to:204});
    expect(chartVisibleRange(mergeChartCandles(bars.slice(-200),bars),DEFAULT_CHART_BARS)).toEqual({from:2039.5,to:2164});
  });
  it("retains calendar gaps in a five-day view",()=>{
    const sparse=bars.filter((_,i)=>i<2100||i>=2148);
    const range=chartVisibleRange(sparse,DEFAULT_CHART_BARS)!;
    expect(sparse[Math.ceil(range.from)][0]).toBe(2040*hour);
    expect(sparse.length-Math.ceil(range.from)).toBe(72);
  });
  it("retains all history and handles partial or empty candles",()=>{
    expect(chartVisibleRange(bars,"all")).toEqual({from:-.5,to:2164});
    expect(chartVisibleRange(bars.slice(-20),DEFAULT_CHART_BARS)).toEqual({from:-.5,to:24});
    expect(chartVisibleRange([],DEFAULT_CHART_BARS)).toBeNull();
  });
});
