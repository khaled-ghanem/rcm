import { useEffect, useState } from "react";
import { getLineAdvice, type BatchLine, type LineAdvice } from "../../../shared/api/client";
import { useAuth } from "../../auth";
import { useLang } from "../../../shared/i18n";

export type AdviceState = { status: "idle" | "loading" | "ready"; advice: LineAdvice | null };

/** Fetches the worded advice for a flagged line. Failure is silent: the standard steps are already on the page. */
export function useLineAdvice(batchId: string, line: BatchLine): AdviceState {
  const { token } = useAuth();
  const { lang } = useLang();
  const worth = line.light === "red" || line.light === "yellow" || line.borderline;
  const [state, setState] = useState<AdviceState>({ status: "idle", advice: null });

  useEffect(() => {
    if (!token || !worth) {
      setState({ status: "idle", advice: null });
      return;
    }
    let live = true;
    setState({ status: "loading", advice: null });
    getLineAdvice(token, batchId, line.row, lang)
      .then((advice) => live && setState({ status: "ready", advice }))
      .catch(() => live && setState({ status: "ready", advice: null }));
    return () => {
      live = false;
    };
  }, [token, worth, batchId, line.row, lang]);

  return state;
}
