/**
 * The prices of a stock with its averages, bands and levels, and under them
 * the volume, the RSI and the MACD: one chart, so that a day stands in one line
 * through all of them. What the reading does not hold is not drawn.
 */
import React, { useEffect, useRef } from "react";
import {
  createChart,
  createTextWatermark,
  CandlestickSeries,
  HistogramSeries,
  LineSeries,
  LineStyle,
} from "lightweight-charts";
import { useDir, useT } from "../../i18n/t";
import { ChartReading } from "../../types";

const UP = "#22c55e", DOWN = "#ef4444", QUIET = "#9ca3af", EDGE = "#1f2937";
const PRICES = 300, VOLUME = 64, INDICATOR = 84, DATES = 28;

type Id = "20" | "50" | "200" | "bands" | "support" | "resistance" | "fibonacci";
const COLOR: Record<Id, string> = {
  "20": "#60a5fa", "50": "#f59e0b", "200": "#a78bfa", bands: "#64748b", support: UP, resistance: DOWN, fibonacci: "#b45309",
};
type Points = Array<{ date: string; value: number }>;
/** Drawn through the days. */
const linesOf = (ta: ChartReading) => ([
  ["bands", ta.bb_upper_series], ["bands", ta.bb_lower_series], ["20", ta.ma20_series], ["50", ta.ma50_series], ["200", ta.ma200_series],
] as Array<[Id, Points | undefined]>).filter((x): x is [Id, Points] => !!x[1]?.length);
const fibonacciOf = ({ fibonacci_levels: f }: ChartReading): Array<[string, number]> => (f ? [
  ["23.6%", f.level_236], ["38.2%", f.level_382], ["50%", f.level_500], ["61.8%", f.level_618], ["78.6%", f.level_786],
] as Array<[string, number]> : []).filter(([, x]) => x > 0);
/** Drawn across them, at one price. */
const levelsOf = (ta: ChartReading): Array<[Id, number]> => [
  ...fibonacciOf(ta).map(([, x]): [Id, number] => ["fibonacci", x]),
  ...(ta.resistance_levels ?? []).slice(0, 3).map((x): [Id, number] => ["resistance", x]),
  ...(ta.support_levels ?? []).slice(0, 3).map((x): [Id, number] => ["support", x]),
];

const CandlestickChart: React.FC<{ ta: ChartReading }> = ({ ta }) => {
  const t = useT();
  const dir = useDir();
  const box = useRef<HTMLDivElement>(null);
  const volume = t("Volume", "מחזור מסחר");

  useEffect(() => {
    if (!box.current || !ta.price_history?.length) return;
    const c = createChart(box.current, {
      autoSize: true,
      layout: {
        background: { color: "#111827" }, textColor: QUIET,
        panes: { enableResize: false, separatorColor: EDGE },
      },
      grid: { vertLines: { color: `${EDGE}50` }, horzLines: { color: `${EDGE}50` } },
      rightPriceScale: { borderColor: EDGE, entireTextOnly: true },
      timeScale: { borderColor: EDGE, rightOffset: 2 },
      // Dates in the app's language. By default they are in the phone's, so
      // a phone set to Hebrew showed Hebrew months under an English app.
      localization: { locale: document.documentElement.lang || navigator.language },
      // The wheel and a vertical swipe belong to the page: these charts fill
      // most of a screen, and it looked stuck when they zoomed instead.
      // Dragging sideways moves through the days, pinching zooms.
      handleScroll: { mouseWheel: false, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false },
      handleScale: { mouseWheel: false, pinch: true, axisPressedMouseMove: true, axisDoubleClickReset: true },
    });
    const still = { priceLineVisible: false, lastValueVisible: false };
    const points = (x: Points) => x.map((p) => ({ time: p.date, value: p.value }));

    const candles = c.addSeries(CandlestickSeries, {
      upColor: UP, downColor: DOWN, borderUpColor: UP, borderDownColor: DOWN, wickUpColor: `${UP}80`, wickDownColor: `${DOWN}80`,
      priceLineColor: "#e5e7eb",  // the last price, apart from the green of support and the red of resistance
    });
    candles.setData(ta.price_history.map((b) => ({ time: b.date, open: b.open, high: b.high, low: b.low, close: b.close })));
    for (const [id, x] of linesOf(ta)) {
      c.addSeries(LineSeries, { ...still, color: COLOR[id], lineWidth: 1, lineStyle: id === "bands" ? LineStyle.Dashed : LineStyle.Solid, crosshairMarkerVisible: false })
        .setData(points(x));
    }
    for (const [id, price] of levelsOf(ta)) {
      candles.createPriceLine({ price, color: COLOR[id], lineWidth: 1, lineStyle: LineStyle.Dotted, axisLabelVisible: id !== "fibonacci", title: "" });
    }
    // Which Fibonacci level is which, at its beginning. The library writes the
    // names of lines at their end, over the newest days.
    candles.attachPrimitive({
      paneViews: () => [{ zOrder: () => "top", renderer: () => ({ draw: (target) => target.useMediaCoordinateSpace(({ context }) => {
        context.font = "10px sans-serif";
        context.textBaseline = "middle";
        for (const [name, price] of fibonacciOf(ta)) {
          const y = candles.priceToCoordinate(price);
          if (y === null) continue;
          context.fillStyle = "#111827d9";
          context.fillRect(0, y - 7, context.measureText(name).width + 6, 14);
          context.fillStyle = QUIET;
          context.fillText(name, 3, y);
        }
      }) }) }],
    });
    c.panes()[0].setStretchFactor(PRICES);

    /** One more under the last, with its name in its corner. */
    const panel = (name: string, height: number) => {
      const pane = c.addPane(true);
      pane.setStretchFactor(height);
      createTextWatermark(pane, { horzAlign: "left", vertAlign: "top", lines: [{ text: name, color: QUIET, fontSize: 11, lineHeight: 20 }] });
      return pane;
    };
    const traded = panel(volume, VOLUME).addSeries(HistogramSeries, { ...still, priceFormat: { type: "volume" } });
    traded.setData(ta.price_history.map((b) => ({ time: b.date, value: b.volume, color: `${b.close >= b.open ? UP : DOWN}70` })));
    traded.priceScale().applyOptions({ scaleMargins: { top: 0.3, bottom: 0 } });  // room for the name
    if (ta.rsi_series?.length) {
      const rsi = panel("RSI (14)", INDICATOR).addSeries(LineSeries, {
        ...still, color: "#818cf8", lineWidth: 2, priceFormat: { type: "price", precision: 0, minMove: 1 },
        autoscaleInfoProvider: () => ({ priceRange: { minValue: 0, maxValue: 100 } }),
      });
      rsi.setData(points(ta.rsi_series));
      for (const [price, color] of [[70, DOWN], [30, UP]] as const) {
        rsi.createPriceLine({ price, color, lineWidth: 1, lineStyle: LineStyle.Dotted, axisLabelVisible: true, title: "" });
      }
    }
    if (ta.macd_series?.length) {
      panel("MACD (12, 26, 9)", INDICATOR).addSeries(HistogramSeries, { ...still, priceFormat: { type: "price", precision: 2, minMove: 0.01 } })
        .setData(ta.macd_series.map((p) => ({ time: p.date, value: p.value, color: `${p.value >= 0 ? UP : DOWN}90` })));
    }
    c.timeScale().fitContent();
    return () => c.remove();
  }, [ta, volume]);

  if (!ta.price_history?.length) return <p className="text-sm text-gray-400">{t("The chart did not load.", "הגרף לא נטען.")}</p>;

  const average = (n: number) => t("{n}-day average", "ממוצע {n} יום", { n });
  const names: Record<Id, string> = {
    "20": average(20), "50": average(50), "200": average(200), bands: t("Bollinger bands", "רצועות בולינגר"),
    support: t("Support", "תמיכה"), resistance: t("Resistance", "התנגדות"), fibonacci: t("Fibonacci", "פיבונאצ'י"),
  };
  const drawn = new Set([...linesOf(ta), ...levelsOf(ta)].map(([id]) => id));
  return (
    <div dir={dir} className="bg-gray-900 rounded-2xl border border-gray-800 overflow-hidden">
      <div className="flex flex-wrap gap-x-4 gap-y-1 px-3 py-2 text-xs text-gray-400 border-b border-gray-800">
        {(["20", "50", "200", "bands", "support", "resistance", "fibonacci"] as Id[]).filter((id) => drawn.has(id)).map((id) => (
          <span key={id} className="flex items-center gap-1.5"><span className="w-3 h-0.5" style={{ background: COLOR[id] }} aria-hidden />{names[id]}</span>
        ))}
      </div>
      <div ref={box} dir="ltr" style={{ height: PRICES + VOLUME + DATES + (ta.rsi_series?.length ? INDICATOR : 0) + (ta.macd_series?.length ? INDICATOR : 0) }} />
    </div>
  );
};

export default CandlestickChart;
