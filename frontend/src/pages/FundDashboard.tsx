/**
 * The admin's page: is everything working, the List of 20 against the market,
 * the AI contest beside it, the alerts, what the AI costs, who the users are.
 * What runs by itself has no button here, and what is seldom needed is folded.
 */
import React from "react";
import AdvicePanel from "../components/Admin/AdvicePanel";
import ContestPanel from "../components/Admin/ContestPanel";
import DemoAccountsPanel from "../components/Admin/DemoAccountsPanel";
import ExplanationsPanel from "../components/Admin/ExplanationsPanel";
import MonthlyListPanel from "../components/Admin/MonthlyListPanel";
import QuickAlertsPanel from "../components/Admin/QuickAlertsPanel";
import SystemPanel from "../components/Admin/SystemPanel";
import UserStatsPanel from "../components/Admin/UserStatsPanel";
import { useLanguage, useT } from "../i18n/t";

const FundDashboard: React.FC = () => {
  const t = useT();
  return (
    <div dir={useLanguage() === "he" ? "rtl" : "ltr"} className="space-y-6">
      <h1 className="text-2xl font-bold">{t("System Control Panel", "לוח ניהול מערכת")}</h1>
      <div className="grid gap-6 lg:grid-cols-2 items-start">
        <div className="space-y-6 min-w-0">
          <SystemPanel />
          <MonthlyListPanel />
          <AdvicePanel />
          <ContestPanel />
          <QuickAlertsPanel />
        </div>
        <div className="space-y-6 min-w-0">
          <ExplanationsPanel />
          <UserStatsPanel />
          <DemoAccountsPanel />
        </div>
      </div>
    </div>
  );
};

export default FundDashboard;
