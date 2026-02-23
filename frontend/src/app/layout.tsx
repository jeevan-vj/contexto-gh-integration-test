import "./globals.css";
import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Contexto",
  description: "Multi-tenant support knowledge base",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
