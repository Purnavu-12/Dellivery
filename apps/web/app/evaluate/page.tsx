import type { Metadata } from "next";
import { Evaluation } from "./evaluation";
import "./judge.css";

export const metadata: Metadata = {
  title: "Dellivery | Shipment evaluator",
  description: "Run a delivery recovery conversation on a TMS sandbox shipment.",
  robots: { index: false, follow: false },
};

export default function EvaluatePage() {
  return <Evaluation />;
}
