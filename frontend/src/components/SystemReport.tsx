"use client";

import { useState } from "react";
import { getSystemReport } from "@/lib/api";
import { copyText } from "@/lib/clipboard";
import { useI18n } from "@/lib/i18n";
import { errorText } from "@/lib/translate";

const BUTTON =
  "shrink-0 rounded border border-[#4c2d23] bg-[#1a0e10] px-2.5 py-1 text-[11px] font-medium text-[#dfba78] transition hover:border-[#dfba78]";

/** The text for a bug report. It is shown first, so everyone sees what they are about to paste. */
export default function SystemReport() {
  const { t } = useI18n();
  const [report, setReport] = useState("");
  const [notice, setNotice] = useState("");

  const show = async () => {
    setNotice("");
    try {
      setReport(await getSystemReport());
    } catch (err) {
      setNotice(errorText("err.system_report", err));
    }
  };

  const copy = async () => setNotice(t((await copyText(report)) ? "report.copied" : "report.copy_failed"));

  return (
    <div className="space-y-2 rounded border border-[#3a1e20] bg-[#090607] p-4 text-xs">
      <div className="flex items-center justify-between gap-2">
        <span className="text-sm font-semibold text-[#f3e9dc]">{t("report.title")}</span>
        <button type="button" className={BUTTON} onClick={report ? copy : show}>
          {t(report ? "report.copy" : "report.show")}
        </button>
      </div>
      <p className="text-[#9c8985]">{t("report.desc")}</p>
      {report && (
        <pre className="max-h-60 select-text overflow-auto whitespace-pre-wrap break-words rounded border border-[#321d1f] bg-[#080405] p-2 font-mono text-[10.5px] text-[#dcd1c7]">
          {report}
        </pre>
      )}
      {notice && <p className="text-[#e9cf94]">{notice}</p>}
    </div>
  );
}
