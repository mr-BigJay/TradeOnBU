import { describe, expect, it } from "vitest";
import { zoneOrigin, zoneSpan } from "./srZoneGeometry";

const bars=[
  [1000,105,110,100,106],
  [2000,106,108,102,107],
  [3000,107,115,105,110],
  [4000,110,115.5,109,111],
  [5000,111,113,108,112],
] as const;
describe("S&R zone origin and clipping",()=>{
  it("uses the first actual recorded pivot in the zone, not the last candle",()=>{
    expect(zoneOrigin(bars,{first:3000,touch_times:[4000,3000],low:114.8,high:115.7})).toBe(3000);
  });
  it("does not invent a pivot at an unrelated bar",()=>{
    expect(zoneOrigin(bars,{first:1000,touch_times:[2000],low:114.8,high:115.7})).toBeNull();
    expect(zoneOrigin(bars,{first:0,touch_times:[],low:99,high:101})).toBeNull();
  });
  it("accepts a historical low or high in a merged/role-flipped band",()=>{
    expect(zoneOrigin(bars,{first:1000,touch_times:[1000,2000],low:99.5,high:102.5})).toBe(1000);
  });
  it("extends continuously from origin to future, clipped at pane edges",()=>{
    expect(zoneSpan(80,400,600,8)).toEqual({start:80,future:404,end:595});
    expect(zoneSpan(-30,400,600,8)).toEqual({start:0,future:404,end:595});
    expect(zoneSpan(80,700,600,8)).toEqual({start:80,future:595,end:595});
    expect(zoneSpan(650,700,600,8)).toBeNull();
    expect(zoneSpan(80,null,600,8)).toBeNull();
  });
});
