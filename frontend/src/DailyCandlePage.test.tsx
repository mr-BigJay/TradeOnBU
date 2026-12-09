import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { DailyCandlePage } from "./DailyCandlePage";

const menu=[{id:"rangebreak",label:"RangeBreak A/B",short:"RB"},{id:"daily-candle",label:"استراتژی کندل روزانه",short:"DC"}];
describe("Daily Candle isolated UI",()=>{
  it("defaults to offline without invented account or market data",()=>{
    const spy=vi.spyOn(globalThis,"fetch");
    try {
      render(<DailyCandlePage menu={menu}/>);
      expect(screen.queryByText("BTCUSDT")).toBeNull();
      expect(screen.getByText(/در انتظار اتصال موتور مستقل؛/)).toBeTruthy();
      expect(screen.getByRole("button",{name:"Top 50"}).getAttribute("aria-pressed")).toBe("true");
      expect(screen.getByRole("link",{name:/RangeBreak A\/B/}).getAttribute("href")).toBe("#/rangebreak");
      expect(spy).not.toHaveBeenCalled();
    } finally {spy.mockRestore();}
  });
  it("only shows sample data after opting in and filters it",()=>{
    render(<DailyCandlePage menu={menu}/>);
    fireEvent.click(screen.getByRole("button",{name:"نمایش نمونه طراحی"}));
    expect(screen.getByText("پیش‌نمایش · داده فرضی")).toBeTruthy();
    expect(screen.getByText("BTCUSDT")).toBeTruthy();
    fireEvent.click(within(screen.getByRole("group",{name:"فیلتر جهت"})).getByRole("button",{name:"SHORT"}));
    expect(screen.queryByText("BTCUSDT")).toBeNull();
    expect(screen.getByText("ETHUSDT")).toBeTruthy();
    fireEvent.change(screen.getByRole("textbox",{name:"جستجوی نماد"}),{target:{value:"BNB"}});
    expect(screen.queryByText("ETHUSDT")).toBeNull();
    fireEvent.click(screen.getByRole("button",{name:"BNBUSDT"}));
    expect(screen.getByText("BNBUSDT · SHORT")).toBeTruthy();
    fireEvent.click(screen.getByRole("button",{name:"خروج از پیش‌نمایش"}));
    expect(screen.queryByText("BNBUSDT")).toBeNull();
  });
  it("switches the local basket and account controls",()=>{
    render(<DailyCandlePage menu={menu}/>);
    fireEvent.click(screen.getByRole("button",{name:"Top 20"}));
    expect(screen.getByRole("button",{name:"Top 20"}).getAttribute("aria-pressed")).toBe("true");
    fireEvent.click(screen.getByRole("button",{name:/V4-G/}));
    expect(screen.getByRole("button",{name:/V4-G/}).getAttribute("aria-pressed")).toBe("true");
  });
});
