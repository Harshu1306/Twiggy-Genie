"use client";

import type { ReactNode } from "react";
import { Sparkles } from "lucide-react";
import {
  DeliveryRiderIllustration,
  RotatingPizzaBadge,
} from "./DeliveryRiderIllustration";

const TRUE_FACTS = [
  { value: "6", label: "Cities" },
  { value: "120", label: "Restaurants" },
  { value: "3,000", label: "Dishes" },
] as const;

interface AuthShowcaseLayoutProps {
  subtitle: string;
  children: ReactNode;
}

export function AuthShowcaseLayout({
  subtitle,
  children,
}: AuthShowcaseLayoutProps) {
  return (
    <div className="relative min-h-screen overflow-x-clip bg-[#FAF6EE] text-[#2B2321]">
      {/* Desktop bright yellow (#F4DC6B) architectural vertical band */}
      <div
        aria-hidden="true"
        className="pointer-events-none fixed inset-y-0 left-[37%] hidden w-[21%] bg-[#F4DC6B] lg:block"
      />

      <div className="relative mx-auto flex min-h-screen max-w-7xl flex-col justify-center px-4 py-6 sm:px-6 lg:grid lg:grid-cols-12 lg:items-center lg:gap-8 lg:px-8 lg:py-10">
        {/* Left: Brand, Headline & True Facts */}
        <section className="animate-fade-up lg:col-span-4 lg:pr-4">
          <div className="inline-flex items-center gap-2 rounded-full border border-[#E6DDD0] bg-white px-3.5 py-1.5 shadow-xs">
            <span className="flex h-6 w-6 items-center justify-center rounded-full bg-[#F4DC6B] text-[#2B2321]">
              <Sparkles className="h-3.5 w-3.5" />
            </span>
            <span className="font-display text-sm font-extrabold tracking-tight text-[#2B2321]">
              Twiggy Genie
            </span>
          </div>

          <h1 className="font-display mt-5 text-4xl font-extrabold leading-[1.04] text-[#2B2321] sm:text-5xl">
            Food ordering,{" "}
            <span className="relative inline-block">
              <span className="relative z-10">just ask</span>
              <span
                aria-hidden="true"
                className="absolute inset-x-0 bottom-1 -z-0 h-3 rounded-full bg-[#F4DC6B]"
              />
            </span>
          </h1>

          <p className="mt-4 max-w-sm text-sm leading-relaxed text-[#6C5F5A]">
            {subtitle}
          </p>

          {/* Only verified dataset facts: 6 cities, 120 restaurants, 3,000 dishes */}
          <dl className="mt-6 grid grid-cols-3 gap-2.5 sm:max-w-sm">
            {TRUE_FACTS.map((fact) => (
              <div
                key={fact.label}
                className="rounded-2xl border border-[#E6DDD0] bg-white/95 px-3 py-3 text-center shadow-xs"
              >
                <dt className="font-display text-lg font-extrabold text-[#2B2321] sm:text-xl">
                  {fact.value}
                </dt>
                <dd className="mt-0.5 text-[11px] font-semibold uppercase tracking-wide text-[#6C5F5A]">
                  {fact.label}
                </dd>
              </div>
            ))}
          </dl>
        </section>

        {/* Middle: Yellow Band Illustration (compact card on mobile, sits over vertical band on desktop) */}
        <section className="my-5 lg:col-span-3 lg:my-0">
          <div className="relative mx-auto flex max-w-sm flex-col items-center justify-center rounded-3xl bg-[#F4DC6B] px-4 py-4 lg:max-w-none lg:bg-transparent lg:px-0 lg:py-8">
            <RotatingPizzaBadge className="mb-1 self-end lg:-mr-4 lg:mb-2" />
            <DeliveryRiderIllustration className="w-56 sm:w-64 lg:w-full lg:scale-110" />
          </div>
        </section>

        {/* Right: Form Card */}
        <section className="animate-fade-up-delay lg:col-span-5">
          <div className="mx-auto w-full max-w-lg rounded-[28px] border border-[#E6DDD0] bg-white p-6 shadow-[0_18px_40px_-24px_rgba(43,35,33,0.28)] sm:p-7">
            {children}
          </div>
        </section>
      </div>
    </div>
  );
}
