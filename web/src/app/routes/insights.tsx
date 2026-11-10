import { Navigate, Route } from "react-router-dom";
import { ServicePage } from "../components/ServicePage";
import { IntelligencePage } from "../pages/IntelligencePage";
import { Has } from "./frame";

/** Denial Insights: the intelligence page (payers, reasons, the Denial X-ray) with its answer-file upload. */
export function insightsRoutes() {
  return (
    <>
      <Route path="/insights" element={<Has product="insights"><ServicePage service="insights"><IntelligencePage /></ServicePage></Has>} />
      <Route path="/intelligence" element={<Navigate to="/insights" replace />} />
    </>
  );
}
