/**
 * The explanations of followed stocks: how many are written, what is waiting
 * and what it costs, what this month has cost, and each text as its readers
 * get it. Writing them costs money, so it asks first. Here too is the pause of
 * all paid AI, which ends by itself.
 */
import React, { useCallback, useEffect, useState } from "react";
import { ExplanationsOverview, StockExplanation as Explanation, marketApi } from "../../api/client";
import { useLanguage } from "../../i18n/t";
import StockExplanation from "../Research/StockExplanation";

const usd = (v: number) => `$${v.toFixed(v < 10 ? 2 : 0)}`;
const PAUSES = [[24, "24 שעות", "24 hours"], [72, "3 ימים", "3 days"], [168, "שבוע", "A week"], [720, "30 יום", "30 days"]] as const;

const ExplanationsPanel: React.FC = () => {
  const he = useLanguage() === "he";
  const L = (h: string, e: string) => (he ? h : e);
  const [data, setData] = useState<ExplanationsOverview | null>(null);
  const [failed, setFailed] = useState<"load" | "act" | null>(null);
  const [ask, setAsk] = useState<"run" | "resume" | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [list, setList] = useState(false);
  const [pausing, setPausing] = useState(false);
  const [texts, setTexts] = useState<Record<string, Explanation | "failed">>({});

  const load = useCallback(async () => {
    try {
      const got = await marketApi.explanations();
      if (!Array.isArray(got?.stocks)) throw new Error("unexpected answer");
      setData(got);
      setFailed(null);
    } catch { setFailed("load"); }
  }, []);
  useEffect(() => { load(); }, [load]);
  const st = data?.status;
  const running = st?.state === "running" && Date.now() - new Date(st.at).getTime() < 10 * 60000;
  useEffect(() => {
    if (!running && failed !== "load") return;
    const id = setInterval(load, running ? 4000 : 20000);
    return () => clearInterval(id);
  }, [running, failed, load]);

  const act = async () => {
    const what = ask;
    setAsk(null);
    try {
      if (what === "resume") await marketApi.resumeAnalyses();
      else { await marketApi.runExplanations(); setOpen(null); }
      await load();
    } catch { setFailed("act"); }
  };
  const pause = async (hours: number) => {
    setPausing(false);
    try { await marketApi.pauseAnalyses(hours); await load(); } catch { setFailed("act"); }
  };
  // By when it was written, so that a new text replaces the one read before.
  const keyOf = (s: { symbol: string; written_at: string | null }) => `${s.symbol} ${s.written_at}`;
  const show = (s: { symbol: string; written_at: string | null }) => {
    const key = keyOf(s);
    setOpen(open === s.symbol ? null : s.symbol);
    if (texts[key] && texts[key] !== "failed") return;
    marketApi.explanation(s.symbol).then((x) => setTexts((o) => ({ ...o, [key]: x }))).catch(() => setTexts((o) => ({ ...o, [key]: "failed" })));
  };

  const day = (x: string) => new Date(x).toLocaleDateString(he ? "he-IL" : undefined);
  const ready = data?.stocks.filter((s) => s.status === "ok").length ?? 0;
  const WHY = { new: L("מחכה", "waiting"), better: L("ייכתב מחדש בנוסח החדש", "to be written again, in the new style"), month: L("מחכה לעדכון חודשי", "waiting for its monthly update"),
                moved: L("המחיר זז הרבה, מחכה לעדכון", "the price moved far, waiting"), results: L("יצא דוח חדש, מחכה לעדכון", "new results, waiting") };
  const btn = "rounded-lg px-4 py-2 text-sm";

  return (
    <div dir={he ? "rtl" : "ltr"} className="bg-gray-900 rounded-2xl p-5 border border-gray-800 space-y-4 text-sm">
      <h3 className="font-bold text-base">📝 {L("הסברים והוצאות AI", "Explanations and AI costs")}</h3>
      {failed === "load" && !data && <p className="text-blue-300">{L("השרת מתעדכן כרגע. המסך ייטען לבד.", "The server is being updated. This will load by itself.")}</p>}
      {failed === "act" && <p className="text-red-400">{L("הפעולה נכשלה. נסה שוב.", "That failed. Try again.")}</p>}

      {data && (<>
        <div className="grid grid-cols-3 gap-3 text-center">
          {([[L("מניות", "Stocks"), data.stocks.length], [L("עם הסבר", "Explained"), ready],
             [L("AI החודש", "AI this month"), usd(data.spend.total)]] as const).map(([name, v]) => (
            <div key={name} className="bg-gray-800/50 rounded-xl p-3">
              <p className="text-gray-400">{name}</p>
              <p className="text-xl font-bold mt-1"><bdi dir="ltr">{v}</bdi></p>
            </div>
          ))}
        </div>
        <p className="text-gray-500 leading-relaxed">{L(`התקרה לכל ה־AI, כולל החדשות מ־X, היא ${usd(data.spend.cap)} בחודש. כשמגיעים אליה הכול עוצר עד החודש הבא.`,
          `The cap for all AI, the news from X included, is ${usd(data.spend.cap)} a month. When it is reached everything stops until the next month.`)}</p>

        {running && st && <p className="text-blue-300">{L(`כותב: ${st.done + st.no_data} מתוך ${st.total || "..."}. אפשר לעזוב את הדף.`, `Writing: ${st.done + st.no_data} of ${st.total || "..."}. You can leave the page.`)}</p>}
        {!running && st?.state === "stopped" && <p className="text-amber-300">{L("הריצה האחרונה נעצרה:", "The last run stopped:")} {st.error?.startsWith("a provider") ? L("ספק נתונים או AI לא ענה. היא תמשיך לבד מחר.", "a data or AI provider did not answer. It goes on by itself tomorrow.") : st.error?.startsWith("paused") ? L("הניתוחים מושהים, או שהגעת לתקרה.", "paused, or at the month's cap.") : <bdi dir="ltr">{st.error}</bdi>}</p>}

        {ask ? (
          <div className="bg-amber-950/40 border border-amber-700/50 rounded-xl p-3 space-y-3">
            <p className="text-amber-200 leading-relaxed">
              {ask === "run" ? L(`לכתוב הסבר ל־${data.waiting} מניות? העלות המשוערת: כ־${usd(data.cost_usd)}.`, `Write ${data.waiting} explanations? Estimated cost: about ${usd(data.cost_usd)}.`)
                : L(`לבטל את ההשהיה? יחזרו לרוץ רק ההסבר על המניות במעקב (כ־${usd(data.cost_usd)} עכשיו) וקריאת חדשות, עד ${usd(data.spend.cap)} בחודש.`,
                    `End the pause? Only the explanations of followed stocks (about ${usd(data.cost_usd)} now) and the news reading start again, up to ${usd(data.spend.cap)} a month.`)}
            </p>
            <div className="flex gap-2">
              <button onClick={act} className={`${btn} bg-amber-600 hover:bg-amber-700`}>{L("כן", "Yes")}</button>
              <button onClick={() => setAsk(null)} className={`${btn} bg-gray-800 hover:bg-gray-700`}>{L("ביטול", "Cancel")}</button>
            </div>
          </div>
        ) : pausing ? (
          <div className="bg-amber-950/40 border border-amber-700/50 rounded-xl p-3 space-y-3">
            <p className="text-amber-200 leading-relaxed">{L("לכמה זמן לעצור? ייעצרו ההסברים והתראות החדשות. בחירת 20 המניות, הניתוח הטכני, ההתראה על תנועה חריגה ועדכון הבוקר ממשיכים, כי הם חינם.",
              "For how long? The explanations and the news alerts stop. Choosing the 20 stocks, the technical analysis, the alert on an unusual move and the morning update go on: they are free.")}</p>
            <div className="flex flex-wrap gap-2">
              {PAUSES.map(([hours, h, e]) => <button key={hours} onClick={() => pause(hours)} className={`${btn} bg-amber-600 hover:bg-amber-700`}>{L(h, e)}</button>)}
              <button onClick={() => setPausing(false)} className={`${btn} bg-gray-800 hover:bg-gray-700`}>{L("ביטול", "Cancel")}</button>
            </div>
          </div>
        ) : (<>
          {data.pause.paused && <p className="text-amber-300">{L("ה־AI בתשלום מושהה", "Paid AI is paused")}{data.pause.until && <> {L("עד", "until")} {day(data.pause.until)}</>}.</p>}
          <div className="flex flex-wrap gap-2">
            {data.pause.paused ? <button onClick={() => setAsk("resume")} className={`${btn} bg-blue-600 hover:bg-blue-700`}>{L("בטל השהיה", "End the pause")}</button>
              : data.waiting > 0 && !running && <button onClick={() => setAsk("run")} className={`${btn} bg-blue-600 hover:bg-blue-700`}>{L(`כתוב הסבר ל־${data.waiting} מניות`, `Write ${data.waiting} explanations`)} (<bdi dir="ltr">{usd(data.cost_usd)}</bdi>)</button>}
            <button onClick={() => setList(!list)} aria-expanded={list} className={`${btn} bg-gray-800 hover:bg-gray-700`}>{L("ההסברים", "The explanations")} <span aria-hidden>{list ? "▲" : "▼"}</span></button>
            <button onClick={() => setPausing(true)} className={`${btn} bg-gray-800 hover:bg-gray-700`}>{data.pause.paused ? L("הארך השהיה", "Pause for longer") : L("עצור AI בתשלום", "Pause paid AI")}</button>
          </div>
        </>)}

        {list && <div className="text-xs">
          {data.stocks.length === 0 && <p className="text-gray-400">{L("אין כרגע מניות להסביר.", "There are no stocks to explain at the moment.")}</p>}
          {data.stocks.map((s) => (
            <div key={s.symbol} className="border-t border-gray-800 py-2">
              <div className="flex items-center gap-3">
                <div className="min-w-0 flex-1">
                  <p className="flex items-baseline gap-2"><b className="font-mono">{s.symbol}</b><span dir="ltr" className="text-gray-500 truncate">{s.name}</span></p>
                  <p className={s.waiting ? "text-amber-300" : s.status === "ok" ? "text-green-400" : "text-gray-500"}>
                    {s.waiting ? WHY[s.waiting] : s.status === "ok" ? `${L("מוכן", "ready")} · ${day(s.written_at!)}` : L("אין מספיק נתונים", "not enough data")}
                  </p>
                </div>
                {s.status === "ok" && <button onClick={() => show(s)} aria-expanded={open === s.symbol} className="shrink-0 border border-gray-700 rounded-lg px-3 py-1.5 text-gray-300">{open === s.symbol ? L("סגור", "Close") : L("קרא", "Read")}</button>}
              </div>
              {open === s.symbol && (
                <div className="mt-3 bg-gray-800/40 rounded-xl p-4">
                  {!texts[keyOf(s)] ? <p className="text-gray-400">{L("טוען...", "Loading...")}</p>
                    : texts[keyOf(s)] === "failed" ? <p className="text-red-400">{L("הטקסט לא נטען. סגור ופתח שוב.", "The text did not load. Close and open it again.")}</p>
                    : <StockExplanation e={texts[keyOf(s)] as Explanation} />}
                </div>
              )}
            </div>
          ))}
        </div>}
      </>)}
    </div>
  );
};

export default ExplanationsPanel;
