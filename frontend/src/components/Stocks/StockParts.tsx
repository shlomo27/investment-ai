/**
 * What there is to read on a stock, the same on the list and on the watchlist:
 * its technical analysis and the company explained, one of them open at a time.
 */
import React from "react";
import { Situation } from "../../api/client";
import { useT } from "../../i18n/t";
import ExplanationBox from "./ExplanationBox";
import TechnicalView from "./TechnicalView";

export type Part = "technical" | "explanation";

export const PartButtons: React.FC<{ open: Part | null; onOpen: (part: Part | null) => void }> = ({ open, onOpen }) => {
  const t = useT();
  const parts: Array<[Part, string]> = [["technical", t("Technical analysis", "ניתוח טכני")], ["explanation", t("Explanation", "הסבר")]];
  return (
    <>
      {parts.map(([part, name]) => (
        <button key={part} onClick={() => onOpen(open === part ? null : part)} aria-expanded={open === part}
                className={`shrink-0 rounded-lg px-3 py-1.5 text-sm border ${open === part ? "bg-gray-700 border-gray-600 text-white" : "border-gray-700 text-gray-300 hover:text-white"}`}>
          {name} <span aria-hidden className="text-xs">{open === part ? "▲" : "▼"}</span>
        </button>
      ))}
    </>
  );
};

export const OpenPart: React.FC<{ part: Part; symbol: string; s?: Situation | null }> = ({ part, symbol, s }) =>
  part === "technical" ? <TechnicalView symbol={symbol} s={s} /> : <ExplanationBox symbol={symbol} />;
