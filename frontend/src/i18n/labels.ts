/**
 * Display names for the signal and recommendation codes. The pages printed
 * the raw codes ("BUY_NOW", "STRONG_SELL") in every language. Literal t()
 * calls, so the string scanner sees them.
 */
import type { TFunction } from "./t";

export function timingLabel(t: TFunction, signal?: string | null): string {
  switch ((signal || "").toUpperCase()) {
    case "STRONG_BUY": return t("Strong buy", "קנייה חזקה");
    case "BUY_NOW": return t("Buy", "קנייה");
    case "WAIT": return t("Wait", "המתנה");
    case "SELL_NOW": return t("Sell", "מכירה");
    case "STRONG_SELL": return t("Strong sell", "מכירה חזקה");
    default: return (signal || "—").replace(/_/g, " ");
  }
}

export function recTypeLabel(t: TFunction, type?: string | null): string {
  switch ((type || "").toUpperCase()) {
    case "STRONG_BUY": return t("Strong buy", "קנייה חזקה");
    case "BUY": return t("Buy", "קנייה");
    case "HOLD": return t("Hold", "החזקה");
    case "SELL": return t("Sell", "מכירה");
    case "STRONG_SELL": return t("Strong sell", "מכירה חזקה");
    default: return (type || "—").replace(/_/g, " ");
  }
}
