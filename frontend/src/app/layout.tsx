import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Twiggy Genie — Food ordering, just ask",
  description:
    "Order food safely across 6 cities, 120 restaurants, and 3,000 dishes with Twiggy Genie.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-[#FAF6EE] text-[#2B2321] antialiased selection:bg-[#F4DC6B] selection:text-[#2B2321]">
        {children}
      </body>
    </html>
  );
}
