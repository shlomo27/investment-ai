/**
 * What the AI models advise on the chart analysis. Only the admin sees it, and
 * it changes nothing by itself: the answers are copied out, and every idea is
 * tried on the past first. See backend app/services/advice.py.
 */
import React, { useCallback, useEffect, useState } from "react";
import { Advice, monthlyApi } from "../../api/client";
import { useLanguage } from "../../i18n/t";

const AdvicePanel: React.FC = () => {
  const he = useLanguage() === "he";
  const L = (h: string, e: string) => (he ? h : e);
  const [data, setData] = useState<Advice | null>(null);
  const [failed, setFailed] = useState(false);
  const [pressed, setPressed] = useState(false);
  const [shown, setShown] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [byHand, setByHand] = useState(false);

  const load = useCallback(async () => {
    try {
      const got = await monthlyApi.advice();
      if (!Array.isArray(got?.advisers)) throw new Error("unexpected answer");
      setData(got);
      setFailed(false);
      if (got.asking) setPressed(false);
    } catch { setFailed(true); }
  }, []);
  useEffect(() => { load(); }, [load]);
  const busy = pressed || !!data?.asking;
  useEffect(() => {
    if (!busy && !failed) return;
    const id = setInterval(load, pressed ? 4000 : 15000);
    return () => clearInterval(id);
  }, [busy, pressed, failed, load]);
  useEffect(() => {
    if (!pressed) return;
    const id = window.setTimeout(() => setPressed(false), 30000);
    return () => window.clearTimeout(id);
  }, [pressed]);

  const ask = async () => {
    setPressed(true);
    setCopied(false);
    try { await monthlyApi.askAdvice(); } catch { setPressed(false); setFailed(true); }
  };

  const all = data?.advisers ?? [];
  const said = all.filter((x) => x.model);
  const left = all.filter((x) => !x.model && x.can);
  const text = said.map((x) => `### ${x.name} (${x.model})\n\n${[x.owner, x.rest].filter(Boolean).join("\n\n=====\n\n")}`).join("\n\n\n");
  const copy = () => {
    const done = navigator.clipboard?.writeText(text);
    if (done) done.then(() => setCopied(true)).catch(() => setByHand(true)); else setByHand(true);
  };
  const why = (x: string) => (x === "no key" ? L("אין מפתח.", "there is no key.") : x === "budget" ? L("ההוצאות על AI עצורות כרגע.", "spending on AI is stopped at the moment.") : x);
  const btn = "rounded-lg px-4 py-2 text-sm";

  return (
    <div dir={he ? "rtl" : "ltr"} className="bg-gray-900 rounded-2xl p-5 border border-gray-800 space-y-4 text-sm">
      <div className="flex items-start justify-between gap-3">
        <h3 className="font-bold text-base">💡 {L("התייעצות על הניתוח הטכני", "Advice on the chart analysis")}</h3>
        <span className="shrink-0 text-xs rounded-full px-2.5 py-1 bg-gray-800 text-gray-300">{L("רק אתה רואה", "Only you see it")}</span>
      </div>
      <p className="text-gray-400 leading-relaxed">{L("כל מנוע מקבל את תוצאות הבדיקה של הניתוח הטכני, ומציע מה עוד לבדוק, מה להראות ללקוח ומה להוריד. זה לא משנה כלום באתר: כל רעיון נבדק קודם על 16 שנים.",
        "Each model is told how every check of the chart analysis came out, and proposes what else to try, what a customer should see and what to take off. It changes nothing on the site: every idea is tried on 16 years first.")}</p>
      {failed && !data && <p className="text-blue-300">{L("השרת מתעדכן כרגע. המסך ייטען לבד.", "The server is being updated. This will load by itself.")}</p>}
      {failed && data && <p className="text-red-400">{L("הפעולה נכשלה. נסה שוב.", "That failed. Try again.")}</p>}

      {(busy || !!said.length || all.some((x) => x.why)) && (
        <ul className="border-t border-gray-800">{all.map((x) => {
          const open = shown === x.key;
          const thinking = x.thinking || (pressed && x.can);
          return (
            <li key={x.key} className="border-b border-gray-800 py-2">
              {x.model ? (
                <button onClick={() => setShown(open ? null : x.key)} aria-expanded={open} className="w-full flex justify-between gap-3 text-start">
                  <span className="text-blue-300">{x.name} <span aria-hidden>{open ? "▲" : "▼"}</span></span>
                  <span className="text-green-400">{L("ענה", "Answered")} ✓</span>
                </button>
              ) : (
                <div className="flex justify-between gap-3">
                  <span>{x.name}</span>
                  <span className={x.why && !thinking ? "text-amber-300" : "text-gray-400"}>{thinking ? L("חושב…", "Thinking…") : x.why ? L("לא ענה", "No answer") : "—"}</span>
                </div>
              )}
              {!x.model && !thinking && x.why && <p className="text-amber-300 text-xs mt-1 leading-relaxed"><bdi>{why(x.why)}</bdi></p>}
              {x.model && open && (
                <div className="pt-3 space-y-3">
                  {x.owner && <p dir="auto" className="whitespace-pre-line leading-relaxed text-gray-200 text-start">{x.owner}</p>}
                  {x.rest && (
                    <details open={!x.owner}>
                      <summary className="cursor-pointer text-gray-400 text-xs">{L("הפירוט המלא, באנגלית", "All the details")}</summary>
                      <p dir="ltr" className="whitespace-pre-wrap break-words leading-relaxed text-gray-300 text-xs text-left mt-2">{x.rest}</p>
                    </details>
                  )}
                  <p className="text-gray-500 text-xs"><bdi dir="ltr">{x.model}, ${x.usd!.toFixed(2)}</bdi></p>
                </div>
              )}
            </li>
          );
        })}</ul>
      )}

      {busy && <p className="text-blue-300 leading-relaxed">{L("הם חושבים עכשיו. זה יכול לקחת עד רבע שעה, ואפשר לעזוב את הדף.", "They are thinking now. It can take a quarter of an hour, and you can leave the page.")}</p>}
      {data && !busy && !!left.length && (
        <button onClick={ask} className={`${btn} ${said.length ? "bg-gray-800 hover:bg-gray-700" : "bg-blue-600 hover:bg-blue-500 font-semibold"}`}>
          {said.length ? L("שאל שוב את מי שלא ענה", "Ask those who did not answer again") : L("שאל את המנועים (בערך $2)", "Ask the models (about $2)")}
        </button>
      )}
      {!busy && !!said.length && (
        <div className="space-y-2">
          <button onClick={copy} className={`${btn} bg-blue-600 hover:bg-blue-500 font-semibold`}>{copied ? L("הועתק ✓", "Copied ✓") : L("העתק את כל התשובות", "Copy all the answers")}</button>
          <p className="text-gray-400 leading-relaxed">{L("אחרי ההעתקה הדבק אותן בשיחה עם Claude, כדי שכל רעיון ייבדק.", "Then paste them into the chat with Claude, so that every idea is tested.")}</p>
          {byHand && <textarea readOnly dir="ltr" value={text} rows={6} onFocus={(e) => e.target.select()} className="w-full rounded-lg bg-gray-800 p-2 text-xs text-gray-200"
            aria-label={L("כל התשובות, להעתקה ביד", "All the answers, to copy by hand")} />}
        </div>
      )}
    </div>
  );
};

export default AdvicePanel;
