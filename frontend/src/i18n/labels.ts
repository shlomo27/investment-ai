/**
 * Display names for the signal and recommendation codes. The pages printed
 * the raw codes ("BUY_NOW", "STRONG_SELL") in every language. Literal t()
 * calls, so the string scanner sees them.
 */
import type { TFunction } from "./t";

export function timingLabel(t: TFunction, signal?: string | null): string {
  switch ((signal || "").toUpperCase()) {
    case "STRONG_BUY": return t("Strong positive momentum", "מומנטום חיובי חזק");
    case "BUY_NOW": return t("Positive momentum", "מומנטום חיובי");
    case "WAIT": return t("Neutral", "ניטרלי");
    case "SELL_NOW": return t("Negative momentum", "מומנטום שלילי");
    case "STRONG_SELL": return t("Strong negative momentum", "מומנטום שלילי חזק");
    default: return (signal || "—").replace(/_/g, " ");
  }
}

/** What the analysis concluded. A view of the company, not an instruction. */
export function recTypeLabel(t: TFunction, type?: string | null): string {
  switch ((type || "").toUpperCase()) {
    case "STRONG_BUY": return t("Very positive", "חיובי מאוד");
    case "BUY": return t("Positive", "חיובי");
    case "HOLD": return t("Neutral", "ניטרלי");
    case "SELL": return t("Negative", "שלילי");
    case "STRONG_SELL": return t("Very negative", "שלילי מאוד");
    default: return (type || "—").replace(/_/g, " ");
  }
}

/** Indicator states (RSI, MACD, averages), which reached the screen as codes. */
export function stateLabel(t: TFunction, code?: string | null): string {
  switch ((code || "").toUpperCase()) {
    case "OVERBOUGHT": return t("Overbought", "קניית יתר");
    case "OVERSOLD": return t("Oversold", "מכירת יתר");
    case "APPROACHING_OVERBOUGHT": return t("Approaching overbought", "מתקרב לקניית יתר");
    case "APPROACHING_OVERSOLD": return t("Approaching oversold", "מתקרב למכירת יתר");
    case "BULLISH": return t("Positive", "חיובי");
    case "BEARISH": return t("Negative", "שלילי");
    case "NEUTRAL": return t("Neutral", "ניטרלי");
    case "NONE": return t("No crossover", "אין חצייה");
    case "NEAR_236": return t("Near the {pct} level", "קרוב לרמת {pct}", { pct: "23.6%" });
    case "NEAR_382": return t("Near the {pct} level", "קרוב לרמת {pct}", { pct: "38.2%" });
    case "NEAR_500": return t("Near the {pct} level", "קרוב לרמת {pct}", { pct: "50%" });
    case "NEAR_618": return t("Near the {pct} level", "קרוב לרמת {pct}", { pct: "61.8%" });
    case "NEAR_786": return t("Near the {pct} level", "קרוב לרמת {pct}", { pct: "78.6%" });
    default: return (code || "—").replace(/_/g, " ");
  }
}

/** "2026-06" as a short month in the reader's own language. */
export function monthLabel(month: string, locale: string): string {
  const [y, m] = month.split("-").map(Number);
  return new Date(y, m - 1, 1).toLocaleDateString(locale, { month: "short", year: "2-digit" });
}

/** Why a standing signal is not what today's score alone would say. */
export function gateText(
  t: TFunction,
  gate?: { rule: string; exit_below?: number; exit_above?: number } | null
): string | null {
  if (gate?.rule === "HOLD_BUY")
    return t("The positive reading stays until the score falls below {n}, so small moves around the threshold do not flip it.",
             "המצב החיובי נשמר עד שהציון יורד מתחת ל-{n}, כדי שתזוזות קטנות סביב הסף לא יהפכו אותו.",
             { n: gate.exit_below ?? 55 });
  if (gate?.rule === "HOLD_SELL")
    return t("The negative reading stays until the score rises above {n}, so small moves around the threshold do not flip it.",
             "המצב השלילי נשמר עד שהציון עולה מעל {n}, כדי שתזוזות קטנות סביב הסף לא יהפכו אותו.",
             { n: gate.exit_above ?? 45 });
  return null;
}
