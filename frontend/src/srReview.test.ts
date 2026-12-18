import {it,expect} from "vitest";
import {reviewWindow} from "./srReview";
const hour=3600000;
const bars=[0,1,2,20,21,22].map(t=>[t*hour]);
const trade={entry:100,stop:95,target:110,zone:{sign:1,low:98,high:99},time:3*hour,ended:22*hour,reason:"TP"};
it("locates entry and exit on their closing candles across session gaps",()=>{
  expect(reviewWindow(bars,trade)).toMatchObject({entry:2,exit:4});
});
it("never substitutes a nearby candle when an exit is missing",()=>{
  expect(reviewWindow(bars,{...trade,ended:9*hour})).toBeNull();
});
it("follows an open setup to the last available bar",()=>{
  expect(reviewWindow(bars,{...trade,ended:undefined})).toMatchObject({entry:2,exit:5});
});
