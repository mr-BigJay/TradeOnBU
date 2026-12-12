// Display only. The scanner still receives the complete candle history.
export function srWindow(frame:string, days=5) {
  return days * (frame==="1h" ? 24 : frame==="4h" ? 6 : 1);
}
