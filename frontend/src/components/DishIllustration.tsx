"use client";

import { matchDishIllustration } from "@/lib/dishIllustration";

interface DishIllustrationProps {
  dishName?: string | null;
  cuisine?: string | null;
  size?: "sm" | "md" | "lg";
  showCaption?: boolean;
}

const SIZE_CLASSES = {
  sm: "h-10 w-10",
  md: "h-12 w-12",
  lg: "h-14 w-14",
};

export function DishIllustration({
  dishName,
  cuisine,
  size = "md",
  showCaption = false,
}: DishIllustrationProps) {
  const meta = matchDishIllustration(dishName, cuisine);

  return (
    <figure className="flex shrink-0 flex-col items-center">
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img
        src={meta.src}
        alt={meta.alt}
        className={`${SIZE_CLASSES[size]} rounded-xl border border-slate-200/70 object-cover`}
      />
      {showCaption && (
        <figcaption className="mt-0.5 text-[9px] leading-tight text-slate-400">
          Illustrative image
        </figcaption>
      )}
    </figure>
  );
}
