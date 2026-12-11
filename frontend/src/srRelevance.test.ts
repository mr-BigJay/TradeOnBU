import { describe,it,expect } from "vitest";
import { visiblePriceBounds,hourlyZoneVisible } from "./srZoneGeometry";

const bars:[number,number,number,number,number][]=[
  [0,1700,1755,1690,1720],
  [3600000,1450,1470,1430,1440],
  [7200000,1440,1460,1400,1442]
];
describe("hourly S/R chart relevance",()=>{
  it("uses only actual visible candle prices and ignores future space",()=>{
    const bounds=visiblePriceBounds(bars,{from:.5,to:12})!;
    expect(bounds.low).toBe(1396.5);
    expect(bounds.high).toBe(1473.5);
    expect(hourlyZoneVisible({low:1463,high:1467},bounds)).toBe(true);
    expect(hourlyZoneVisible({low:1746,high:1755},bounds,true)).toBe(false);
  });
  it("hides distant context by default, including in a zoomed-out view",()=>{
    const bounds=visiblePriceBounds(bars,{from:-2,to:12});
    const zone={low:1746,high:1755,display_scope:"context"};
    expect(hourlyZoneVisible(zone,bounds)).toBe(false);
    expect(hourlyZoneVisible(zone,bounds,true)).toBe(true);
  });
  it("handles empty or future-only ranges",()=>{
    expect(visiblePriceBounds(bars,{from:4,to:12})).toBeNull();
    expect(visiblePriceBounds([],null)).toBeNull();
    expect(hourlyZoneVisible({low:1,high:2},null)).toBe(false);
  });
});
