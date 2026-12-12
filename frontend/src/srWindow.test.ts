import {expect, it} from "vitest";
import {srWindow} from "./srWindow";

it("opens five days and keeps the full 1h history selectable",()=>{
  expect(["1h","4h","1d"].map(frame=>srWindow(frame))).toEqual([120,30,5]);
  expect(srWindow("1h",90)).toBe(2160);
});
