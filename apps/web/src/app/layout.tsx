import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "Poly Packaging ERP", template: "%s · Poly Packaging ERP" },
  description: "Poly Packaging ERP prototype",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased">{children}</body>
    </html>
  );
}
