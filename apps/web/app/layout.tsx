import type { Metadata } from "next";
import "@fontsource-variable/inter";
import "./styles.css";

export const metadata: Metadata = {
  title: "Dellivery | NDR Operations",
  description: "Review failed deliveries, resolve shipments and manage live outreach.",
};

export default function Layout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="en"><body>{children}</body></html>;
}
