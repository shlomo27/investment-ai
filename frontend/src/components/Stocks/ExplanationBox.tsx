/** The explanation of one stock, loaded when it is opened and kept for the visit. */
import React, { useEffect, useState } from "react";
import { ReaderExplanation, monthlyApi } from "../../api/client";
import { useLanguage, useT } from "../../i18n/t";
import StockExplanation from "../Research/StockExplanation";

const kept = new Map<string, ReaderExplanation>();

const ExplanationBox: React.FC<{ symbol: string }> = ({ symbol }) => {
  const t = useT();
  const key = `${useLanguage()}:${symbol}`;
  const [got, setGot] = useState<ReaderExplanation | null>(kept.get(key) ?? null);
  const [failed, setFailed] = useState(false);
  const [tries, setTries] = useState(0);
  useEffect(() => {
    if (kept.has(key)) { setGot(kept.get(key)!); return; }
    let alive = true;
    setGot(null);
    setFailed(false);
    monthlyApi.explanation(symbol).then((x) => {
      if (x.status === "ready") kept.set(key, x);
      if (alive) setGot(x);
    }).catch(() => { if (alive) setFailed(true); });
    return () => { alive = false; };
  }, [key, symbol, tries]);
  // It is being written: look again by itself.
  useEffect(() => {
    if (got?.status !== "preparing") return;
    const id = window.setTimeout(() => setTries((n) => n + 1), 20000);
    return () => window.clearTimeout(id);
  }, [got]);

  if (failed) return (
    <p className="text-sm text-amber-300">{t("The explanation did not load.", "ההסבר לא נטען.")}{" "}
      <button onClick={() => setTries((n) => n + 1)} className="underline">{t("Try again", "נסה שוב")}</button></p>
  );
  if (!got) return <p className="text-sm text-gray-400">{t("Loading...", "טוען...")}</p>;
  if (got.status === "ready") return <StockExplanation e={got} />;
  return (
    <p className="text-sm text-gray-400">
      {got.status === "preparing" ? t("The explanation is being written. It takes about a minute.", "ההסבר נכתב כרגע. זה לוקח בערך דקה.")
        : got.status === "paused" ? t("The explanation will be written soon.", "ההסבר ייכתב בקרוב.")
        : got.status === "no_data" ? t("The company has not reported enough to explain it.", "החברה לא פרסמה מספיק נתונים כדי להסביר אותה.")
        : t("There are explanations for US companies only.", "יש הסבר רק לחברות אמריקאיות.")}
    </p>
  );
};

export default ExplanationBox;
