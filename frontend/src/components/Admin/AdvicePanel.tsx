/**
 * The four AI models build a way of choosing stocks: the last round. Only the
 * admin sees it, and it changes nothing by itself: the answers are copied out,
 * made one, and run on past years. See backend app/services/advice.py.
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
      if (!Array.isArray(got?.advisers) || got.advisers.some((x) => !Array.isArray(x.answers))) throw new Error("unexpected answer");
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
  const said = all.flatMap((x) => x.answers.map((a) => ({ name: x.name, ...a })));
  const left = all.filter((x) => x.can);
  const text = said.map((x) => `### ${x.name} | half ${x.half} | ${x.model}\n${x.before ? `(${x.before})\n` : ""}\n${[x.owner, x.rest].filter(Boolean).join("\n\n=====\n\n")}`).join("\n\n\n");
  const copy = () => {
    const done = navigator.clipboard?.writeText(text);
    if (done) done.then(() => setCopied(true)).catch(() => setByHand(true)); else setByHand(true);
  };
  const why = (x: string) => (x === "no key" ? L("אין מפתח.", "there is no key.") : x === "budget" ? L("ההוצאות על AI עצורות כרגע.", "spending on AI is stopped at the moment.") : x);
  const btn = "rounded-lg px-4 py-2 text-sm";

  return (
    <div dir={he ? "rtl" : "ltr"} className="bg-gray-900 rounded-2xl p-5 border border-gray-800 space-y-4 text-sm">
      <div className="flex items-start justify-between gap-3">
        <h3 className="font-bold text-base">🧪 {L("אלגוריתם של ארבעת המנועים", "An algorithm by the four AI models")}</h3>
        <span className="shrink-0 text-xs rounded-full px-2.5 py-1 bg-gray-800 text-gray-300">{L("רק אתה רואה", "Only you see it")}</span>
      </div>
      <p className="text-gray-400 leading-relaxed">{L("הסבב האחרון: כל מנוע רואה את האלגוריתמים של כל הארבעה ואיך הם הצליחו, וכותב גרסה אחרונה. מארבע הגרסאות נבנה אלגוריתם אחד שבו הרוב מחליט, והוא נבחן על שנים שאף מנוע לא ראה. זה לא משנה כלום באתר.",
        "The last round: each model sees the algorithms of all four and how they did, and writes a last version. The four versions become one algorithm in which the majority decides, and it is tested on years that no model has seen. It changes nothing on the site.")}</p>
      {failed && !data && <p className="text-blue-300">{L("השרת מתעדכן כרגע. המסך ייטען לבד.", "The server is being updated. This will load by itself.")}</p>}
      {failed && data && <p className="text-red-400">{L("הפעולה נכשלה. נסה שוב.", "That failed. Try again.")}</p>}

      {(busy || !!said.length || all.some((x) => x.why)) && (
        <ul className="border-t border-gray-800">{all.map((x) => {
          const open = shown === x.key;
          const thinking = x.thinking || (pressed && x.can);
          const many = x.answers.length, of = many + x.left.length;
          const status = thinking ? L("חושב…", "Thinking…") : !x.left.length ? `${L("סיים", "Done")} ✓` : many ? L(`${many} מתוך ${of}`, `${many} of ${of}`) : x.why ? L("לא ענה", "No answer") : "—";
          const color = thinking ? "text-gray-400" : !x.left.length ? "text-green-400" : x.why || many ? "text-amber-300" : "text-gray-400";
          return (
            <li key={x.key} className="border-b border-gray-800 py-2">
              {many ? (
                <button onClick={() => setShown(open ? null : x.key)} aria-expanded={open} className="w-full flex justify-between gap-3 text-start">
                  <span className="text-blue-300">{x.name} <span aria-hidden>{open ? "▲" : "▼"}</span></span>
                  <span className={color}>{status}</span>
                </button>
              ) : (
                <div className="flex justify-between gap-3"><span>{x.name}</span><span className={color}>{status}</span></div>
              )}
              {!thinking && x.why && <p className="text-amber-300 text-xs mt-1 leading-relaxed"><bdi>{why(x.why)}</bdi></p>}
              {open && x.answers.map((a) => (
                <div key={a.half} className="pt-3 space-y-2">
                  <p className="text-gray-400 text-xs font-semibold">{a.half === "one" ? L("מהחצי הראשון של השנים", "From the first half of the years") : L("מהחצי השני של השנים", "From the second half of the years")}</p>
                  {a.owner && <p dir="auto" className="whitespace-pre-line leading-relaxed text-gray-200 text-start">{a.owner}</p>}
                  {a.problem && <p className="text-amber-300 text-xs leading-relaxed">{L("האלגוריתם כתוב בצורה שהתוכנה לא קוראת. Claude יתקן את זה ידנית בשיחה.", "This algorithm is written in a way that the program cannot read. Claude will put it right by hand in the chat.")}</p>}
                  {a.rest && (
                    <details open={!a.owner}>
                      <summary className="cursor-pointer text-gray-400 text-xs">{L("הפירוט המלא, באנגלית", "All the details")}</summary>
                      <p dir="ltr" className="whitespace-pre-wrap break-words leading-relaxed text-gray-300 text-xs text-left mt-2">{a.rest}</p>
                    </details>
                  )}
                  <p className="text-gray-500 text-xs"><bdi dir="ltr">{a.model}, ${a.usd.toFixed(2)}</bdi></p>
                </div>
              ))}
            </li>
          );
        })}</ul>
      )}

      {busy && <p className="text-blue-300 leading-relaxed">{L("הם חושבים עכשיו. זה יכול לקחת עד חצי שעה, ואפשר לעזוב את הדף.", "They are thinking now. It can take half an hour, and you can leave the page.")}</p>}
      {data && !busy && !!left.length && (
        <button onClick={ask} className={`${btn} ${said.length ? "bg-gray-800 hover:bg-gray-700" : "bg-blue-600 hover:bg-blue-500 font-semibold"}`}>
          {said.length ? L("בקש שוב ממי שלא סיים", "Ask those who did not finish again") : L("בקש מהם גרסה אחרונה (בערך $4)", "Ask them for a last version (about $4)")}
        </button>
      )}
      {!busy && !!said.length && (
        <div className="space-y-2">
          <button onClick={copy} className={`${btn} bg-blue-600 hover:bg-blue-500 font-semibold`}>{copied ? L("הועתק ✓", "Copied ✓") : L("העתק את כל התשובות", "Copy all the answers")}</button>
          <p className="text-gray-400 leading-relaxed">{L("אחרי ההעתקה הדבק אותן בשיחה עם Claude, כדי לבנות את האלגוריתם המשותף ולבחון אותו.", "Then paste them into the chat with Claude, to build the joint algorithm and test it.")}</p>
          {byHand && <textarea readOnly dir="ltr" value={text} rows={6} onFocus={(e) => e.target.select()} className="w-full rounded-lg bg-gray-800 p-2 text-xs text-gray-200"
            aria-label={L("כל התשובות, להעתקה ביד", "All the answers, to copy by hand")} />}
        </div>
      )}
    </div>
  );
};

export default AdvicePanel;
