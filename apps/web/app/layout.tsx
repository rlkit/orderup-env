import type { Metadata } from "next";
import Link from "next/link";
import "./globals.css";

export const metadata: Metadata = {
  title: "Order Agent",
  description: "Episodes and results from the OrderUp ordering environment",
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="en">
      <body>
        <header className="top">
          <Link href="/" className="brand">
            Order Agent
          </Link>
          <span className="muted">OrderUp ordering environment</span>
        </header>
        <main>{children}</main>
      </body>
    </html>
  );
}
