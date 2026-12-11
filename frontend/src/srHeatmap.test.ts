import { describe,it,expect } from "vitest";
import { heatSpan,heatColor } from "./srHeatmap";
describe("S&R observed heatmap",()=>{
  it("only starts beyond the last candle",()=>{
    expect(heatSpan(400,600,8)).toEqual({start:412,end:595});
    expect(heatSpan(400,600,100)).toEqual({start:470,end:595});
    expect(heatSpan(590,600,8)).toBeNull();
    expect(heatSpan(650,600,8)).toBeNull();
    expect(heatSpan(null,600,8)).toBeNull();
    expect(heatSpan(-100,600,8)).toEqual({start:0,end:595});
  });
  it("uses fixed half opacity with color intensity",()=>{
    expect(heatColor(0)).toBe("rgba(68,1,84,0.5)");
    expect(heatColor(1)).toBe("rgba(253,231,37,0.5)");
    expect(heatColor(2)).toBe(heatColor(1));
    expect(heatColor(.5)).toBe("rgba(33,145,140,0.5)");
  });
});
