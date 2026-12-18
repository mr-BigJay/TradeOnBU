import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { SRPage } from "./SRPage";
import { apiFetch } from "./api";
vi.mock("./api",()=>({apiFetch:vi.fn()}));
vi.mock("./SRChart",()=>({
  num:String,zoneColor:()=>"",
  SRChart:({review,frame}:{review?:{time:number};frame:string})=><div>{frame}/{review?.time??"live"}</div>
}));
afterEach(cleanup);
it("opens a selected 1h trade, returns to live and clears selection on symbol change",async()=>{
 const markets=["AAAUSDT","BBBUSDT"].map(symbol=>({symbol,price:100,zones:[],group:"other"}));
 vi.mocked(apiFetch).mockImplementation(async url=>{
   const symbol=String(url).includes("BBBUSDT")?"BBBUSDT":"AAAUSDT";
   return {symbol,markets,ready:true,paper:[],detail:{candles:[],zones:[]},
    symbol_history:symbol==="AAAUSDT"?[3,2,1].map(time=>({time,zone:{sign:1},side:"LONG",status:"closed",reason:"TP",result:2})):[]};
 });
 render(<SRPage/>);
 const cards=await screen.findAllByRole("button",{name:/LONG/});
 expect(cards).toHaveLength(3);
 fireEvent.click(screen.getByText("4H"));
 fireEvent.click(cards[1]);
 expect(await screen.findByText("1h/2")).toBeTruthy();
 fireEvent.click(screen.getByText("بازگشت به چارت زنده"));
 expect(screen.getByText("1h/live")).toBeTruthy();
 fireEvent.click(cards[0]);
 fireEvent.click(screen.getByRole("button",{name:/BBB/}));
 expect(await screen.findByText("هنوز معامله‌ای برای این نماد ثبت نشده.")).toBeTruthy();
 expect(screen.getByText("1h/live")).toBeTruthy();
});
