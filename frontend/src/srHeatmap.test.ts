import { describe,it,expect } from "vitest";
import { heatAnchor,heatSpan,heatColor } from "./srHeatmap";
describe("S&R observed heatmap",()=>{
  it("starts just beyond its anchor candle",()=>{
    expect(heatSpan(400,600,8)).toEqual({start:406,end:595});
    expect(heatSpan(400,600,100)).toEqual({start:452,end:595});
    expect(heatSpan(590,600,8)).toBeNull();
    expect(heatSpan(650,600,8)).toBeNull();
    expect(heatSpan(null,600,8)).toBeNull();
    expect(heatSpan(-100,600,8)).toEqual({start:0,end:595});
  });
  it("uses different rightmost price contacts for different bands",()=>{
    const bars=[
      [1000,49000,49200,48700,48800],
      [2000,48800,48900,47900,48000],
      [3000,48000,48100,46900,47000],
      [4000,47000,47500,46700,47300],
      [5000,47300,47600,47100,47400],
    ] as const;
    expect(heatAnchor(bars,49000,49100)).toBe(1000);
    expect(heatAnchor(bars,48000,48100)).toBe(3000);
    expect(heatAnchor(bars,46900,47000)).toBe(4000);
    expect(heatAnchor(bars,47400,47500)).toBe(5000);
    expect(heatAnchor(bars,51000,51100)).toBe(5000);
    expect(heatAnchor([],49000,49100)).toBeNull();
    expect(heatAnchor(bars,50000,49000)).toBeNull();
  });
  it("includes carried-open bodies and all later wick contacts",()=>{
    const bars=[
      [1000,100,105,99,104],
      [2000,104,106,103,105],
      [3000,105,102,100,101],
      [4000,101,103,98,102],
    ] as const;
    expect(heatAnchor(bars,104.5,105)).toBe(3000);
    expect(heatAnchor(bars,98,99)).toBe(4000);
  });
  it("uses fixed half opacity with color intensity",()=>{
    expect(heatColor(0)).toBe("rgba(68,1,84,0.5)");
    expect(heatColor(1)).toBe("rgba(253,231,37,0.5)");
    expect(heatColor(2)).toBe(heatColor(1));
    expect(heatColor(.5)).toBe("rgba(33,145,140,0.5)");
  });
});
