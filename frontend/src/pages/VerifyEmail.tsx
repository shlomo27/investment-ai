/**
 * The link from the sign-up email. Confirms the address and signs the user
 * in on this device. A link opened on a computer leaves the phone app signed
 * out, so the success screen says the app sign-in now works too.
 */
import React, { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import StatusBarShield from "../components/Layout/StatusBarShield";
import { authApi } from "../api/client";
import { useAppDispatch } from "../store";
import { setUser } from "../store/slices/authSlice";
import { useT } from "../i18n/t";
import { detectLanguage } from "../i18n/languages";

const VerifyEmail: React.FC = () => {
  const t = useT();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  const token = params.get("token") || "";
  const [state, setState] = useState<"working" | "done" | "failed">("working");
  const started = useRef(false);
  const isHe = detectLanguage() === "he";

  useEffect(() => {
    if (started.current) return;
    started.current = true;
    if (!token) { setState("failed"); return; }
    authApi.verifyEmail(token)
      .then((res) => {
        dispatch(setUser(res.user));
        setState("done");
        setTimeout(() => navigate(res.user.is_onboarded ? "/dashboard" : "/onboarding"), 2500);
      })
      .catch(() => setState("failed"));
  }, [token, dispatch, navigate]);

  return (
    <div
      dir={isHe ? "rtl" : "ltr"}
      className="min-h-screen bg-gray-950 flex items-center justify-center px-4"
      style={{ paddingTop: "calc(env(safe-area-inset-top) + 1rem)", paddingBottom: "calc(env(safe-area-inset-bottom) + 1rem)" }}
    >
      <StatusBarShield />
      <div className="w-full max-w-md bg-gray-900 border border-gray-800 rounded-2xl p-6 text-center space-y-3">
        <h1 className="text-xl font-bold text-white">{t("Confirm email", "אימות אימייל")}</h1>
        {state === "working" && (
          <p className="text-gray-400 text-sm">{t("Confirming…", "מאמת…")}</p>
        )}
        {state === "done" && (
          <>
            <p className="text-green-400 text-sm">
              {t("Your email is confirmed. Taking you in…", "האימייל אומת. מעביר אותך למערכת…")}
            </p>
            <p className="text-gray-500 text-xs">
              {t("You can now also sign in on the app with your email and password.",
                 "מעכשיו אפשר להיכנס גם באפליקציה עם האימייל והסיסמה.")}
            </p>
          </>
        )}
        {state === "failed" && (
          <>
            <p className="text-red-400 text-sm">
              {t("This link is not valid or has expired. Sign in to get a new one.",
                 "הקישור אינו תקף או שפג תוקפו. היכנס כדי לקבל קישור חדש.")}
            </p>
            <Link to="/login" className="block text-blue-400 text-sm hover:text-blue-300">
              {t("← Back to sign in", "← חזרה לכניסה")}
            </Link>
          </>
        )}
      </div>
    </div>
  );
};

export default VerifyEmail;
