"use client";

import { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  LocateFixed,
  SlidersHorizontal,
} from "lucide-react";
import { updateProfile } from "@/lib/api";
import {
  DATASET_ALLERGENS,
  parseAllergenInput,
  parseDislikedFoods,
  resolveClientLocationForCity,
} from "@/lib/preferences";
import {
  CITIES,
  type DietType,
  type ProfileUpdateResponse,
  type UserProfile,
} from "@/lib/types";
import { validateOptionalWholeBudget } from "@/lib/validation";

const BUDGET_QUICK_CHIPS = [200, 300, 500, 1000] as const;

const DIET_OPTIONS: { value: DietType; label: string }[] = [
  { value: "veg", label: "Veg" },
  { value: "nonveg", label: "Non-veg" },
  { value: "eggetarian", label: "Eggetarian" },
  { value: "jain", label: "Jain" },
];

interface PreferencesPanelProps {
  profile: UserProfile;
  defaultOpen: boolean;
  onSaved: (updated: ProfileUpdateResponse) => void;
}

export function PreferencesPanel({
  profile,
  defaultOpen,
  onSaved,
}: PreferencesPanelProps) {
  const [open, setOpen] = useState(defaultOpen);
  const [city, setCity] = useState(profile.city);
  const [address, setAddress] = useState(profile.address);
  const [coords, setCoords] = useState<{ lat: number; lng: number } | null>(
    null
  );
  const [locating, setLocating] = useState(false);
  const [locationNote, setLocationNote] = useState<string | null>(null);

  const [diet, setDiet] = useState<DietType>(profile.diet);
  const [budgetText, setBudgetText] = useState(
    profile.default_budget ? String(profile.default_budget) : ""
  );
  const [budgetError, setBudgetError] = useState<string | null>(null);
  const [selectedAllergens, setSelectedAllergens] = useState<string[]>(
    profile.allergens || []
  );
  const [allergenText, setAllergenText] = useState("");
  const [dislikedText, setDislikedText] = useState(
    (profile.disliked_foods || []).join(", ")
  );

  const [saving, setSaving] = useState(false);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setCity(profile.city);
    setAddress(profile.address);
    setDiet(profile.diet);
    setBudgetText(profile.default_budget ? String(profile.default_budget) : "");
    setBudgetError(null);
    setSelectedAllergens(profile.allergens || []);
    setDislikedText((profile.disliked_foods || []).join(", "));
  }, [profile]);

  const liveAllergenParse = useMemo(
    () => parseAllergenInput(selectedAllergens, allergenText),
    [selectedAllergens, allergenText]
  );

  const customPersistedAllergens = useMemo(
    () =>
      selectedAllergens.filter(
        (a) => !(DATASET_ALLERGENS as readonly string[]).includes(a)
      ),
    [selectedAllergens]
  );

  function toggleAllergen(allergen: string) {
    setSelectedAllergens((prev) =>
      prev.includes(allergen)
        ? prev.filter((a) => a !== allergen)
        : [...prev, allergen]
    );
  }

  function removeCustomAllergen(allergen: string) {
    setSelectedAllergens((prev) => prev.filter((a) => a !== allergen));
  }

  function handleCityChange(nextCity: string) {
    setCity(nextCity);
    setCoords(null);
    setLocationNote(null);
  }

  function handleUseCurrentLocation() {
    setLocationNote(null);
    if (typeof navigator === "undefined" || !navigator.geolocation) {
      const fallback = resolveClientLocationForCity(city, null, null);
      setCoords({ lat: fallback.lat, lng: fallback.lng });
      setLocationNote(
        `Current location is unavailable in this browser — using ${city}'s default location.`
      );
      return;
    }

    setLocating(true);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const res = resolveClientLocationForCity(
          city,
          pos.coords.latitude,
          pos.coords.longitude
        );
        setCoords({ lat: res.lat, lng: res.lng });
        setLocationNote(res.note);
        setLocating(false);
      },
      () => {
        const fallback = resolveClientLocationForCity(city, null, null);
        setCoords({ lat: fallback.lat, lng: fallback.lng });
        setLocationNote(
          `Location permission was denied — using ${city}'s default location.`
        );
        setLocating(false);
      },
      { timeout: 8000 }
    );
  }

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setSavedNotice(null);
    setWarnings([]);

    const budgetCheck = validateOptionalWholeBudget(budgetText);
    setBudgetError(budgetCheck.error);
    if (budgetCheck.error) {
      return;
    }

    setSaving(true);
    try {
      const payload: Parameters<typeof updateProfile>[0] = {
        city,
        address: address.trim(),
        diet,
        allergens: selectedAllergens,
        allergen_text: allergenText,
        disliked_foods: parseDislikedFoods(dislikedText),
        default_budget: budgetCheck.value ?? undefined,
        clear_default_budget: budgetCheck.value === null,
        preferences_configured: true,
      };
      if (coords) {
        payload.lat = coords.lat;
        payload.lng = coords.lng;
      }

      const res = await updateProfile(payload);
      setBudgetText(res.default_budget ? String(res.default_budget) : "");
      setSelectedAllergens(res.allergens);
      setDislikedText(res.disliked_foods.join(", "));
      setAllergenText("");
      setWarnings(res.warnings || []);
      setSavedNotice("Preferences saved.");
      onSaved(res);
      if (!res.warnings || res.warnings.length === 0) {
        setOpen(false);
      }
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to save preferences."
      );
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="rounded-3xl border border-[#E6DDD0] bg-white shadow-xs">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="flex w-full items-center justify-between px-4 py-3.5 text-left"
      >
        <div className="flex items-center gap-2.5">
          <span className="flex h-7 w-7 items-center justify-center rounded-xl bg-[#F4DC6B] text-[#2B2321]">
            <SlidersHorizontal className="h-3.5 w-3.5" />
          </span>
          <div>
            <h2 className="font-display text-sm font-extrabold text-[#2B2321]">
              My Food Preferences
            </h2>
            {!open && (
              <p className="text-[11px] text-[#6C5F5A]">
                {profile.city} · {profile.diet}
                {profile.default_budget
                  ? ` · max ₹${profile.default_budget}`
                  : ""}
                {profile.allergens.length > 0
                  ? ` · no ${profile.allergens.join(", ")}`
                  : ""}
                {profile.disliked_foods.length > 0
                  ? ` · skip ${profile.disliked_foods.join(", ")}`
                  : ""}
              </p>
            )}
          </div>
        </div>
        <div className="flex items-center gap-1 rounded-full bg-[#FAF6EE] px-2.5 py-1 text-xs font-bold text-[#2B2321]">
          <span>{open ? "Hide" : "Edit"}</span>
          {open ? (
            <ChevronUp className="h-3.5 w-3.5" />
          ) : (
            <ChevronDown className="h-3.5 w-3.5" />
          )}
        </div>
      </button>

      {!open && customPersistedAllergens.length > 0 && (
        <div
          role="alert"
          className="mx-4 mb-3 flex items-start gap-1.5 rounded-2xl border border-[#E6C84F] bg-[#FBF2C4] px-3 py-2 text-[11px] text-[#2B2321]"
        >
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#8A5A00]" />
          <span>
            Untracked allergen(s) active:{" "}
            <strong>{customPersistedAllergens.join(", ")}</strong>. Ordering is
            blocked until removed in Edit.
          </span>
        </div>
      )}

      {open && (
        <form
          onSubmit={handleSave}
          className="space-y-3.5 border-t border-[#E6DDD0] px-4 py-4 text-xs"
        >
          {!profile.preferences_configured && (
            <p className="rounded-2xl border border-[#E6C84F] bg-[#FBF2C4]/70 px-3 py-2 text-[11px] font-medium text-[#2B2321]">
              Confirm your location, diet, and allergies before your first chat.
              You can edit these anytime.
            </p>
          )}

          {/* Location */}
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <label
                htmlFor="pref-city"
                className="font-bold text-[#2B2321]"
              >
                Location
              </label>
              <button
                type="button"
                disabled={locating}
                onClick={handleUseCurrentLocation}
                className="inline-flex items-center gap-1 rounded-full border border-[#E6DDD0] bg-[#FAF6EE] px-2.5 py-1 text-[11px] font-semibold text-[#2B2321] hover:border-[#2B2321]/50 disabled:opacity-50"
              >
                <LocateFixed className="h-3 w-3" />
                {locating ? "Locating..." : "Use my current location"}
              </button>
            </div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
              <select
                id="pref-city"
                value={city}
                onChange={(e) => handleCityChange(e.target.value)}
                className="rounded-xl border border-[#E6DDD0] bg-[#FFFDF8] px-2.5 py-2 text-xs text-[#2B2321]"
              >
                {CITIES.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
              <input
                id="pref-address"
                type="text"
                value={address}
                onChange={(e) => setAddress(e.target.value)}
                placeholder="Area / delivery address"
                className="rounded-xl border border-[#E6DDD0] bg-[#FFFDF8] px-2.5 py-2 text-xs text-[#2B2321] outline-none focus:border-[#2B2321] focus:ring-2 focus:ring-[#F4DC6B]"
              />
            </div>
            {locationNote && (
              <p className="text-[11px] text-[#6C5F5A]">{locationNote}</p>
            )}
          </div>

          {/* Diet */}
          <div>
            <span className="mb-1.5 block font-bold text-[#2B2321]">Diet</span>
            <div className="grid grid-cols-4 gap-1.5">
              {DIET_OPTIONS.map((opt) => {
                const active = diet === opt.value;
                return (
                  <button
                    key={opt.value}
                    type="button"
                    onClick={() => setDiet(opt.value)}
                    className={`rounded-xl border px-2 py-1.5 text-center text-[11px] font-bold transition ${
                      active
                        ? "border-[#2B2321] bg-[#F4DC6B] text-[#2B2321]"
                        : "border-[#E6DDD0] bg-[#FAF6EE] text-[#6C5F5A] hover:text-[#2B2321]"
                    }`}
                  >
                    {opt.label}
                  </button>
                );
              })}
            </div>
          </div>

          {/* Price preference (uses existing profile.default_budget) */}
          <div className="space-y-1.5">
            <div className="flex items-center justify-between gap-2">
              <span className="font-bold text-[#2B2321]">Price preference</span>
              {budgetText.trim() !== "" && (
                <button
                  type="button"
                  onClick={() => {
                    setBudgetText("");
                    setBudgetError(null);
                  }}
                  className="text-[11px] font-semibold text-[#6C5F5A] hover:text-[#2B2321] hover:underline"
                >
                  Clear limit
                </button>
              )}
            </div>
            <label
              htmlFor="pref-budget"
              className="block text-[11px] font-medium text-[#6C5F5A]"
            >
              Maximum budget per order (₹)
            </label>
            <div className="grid grid-cols-4 gap-1.5">
              {BUDGET_QUICK_CHIPS.map((amount) => {
                const active = budgetText.trim() === String(amount);
                return (
                  <button
                    key={amount}
                    type="button"
                    aria-pressed={active}
                    onClick={() => {
                      setBudgetText(active ? "" : String(amount));
                      setBudgetError(null);
                    }}
                    className={`rounded-xl border px-2 py-1.5 text-center text-[11px] font-bold transition ${
                      active
                        ? "border-[#2B2321] bg-[#F4DC6B] text-[#2B2321]"
                        : "border-[#E6DDD0] bg-[#FAF6EE] text-[#2B2321] hover:border-[#2B2321]/50"
                    }`}
                  >
                    ₹{amount}
                  </button>
                );
              })}
            </div>
            <input
              id="pref-budget"
              type="text"
              inputMode="numeric"
              value={budgetText}
              onChange={(e) => {
                setBudgetText(e.target.value);
                if (budgetError) setBudgetError(null);
              }}
              aria-invalid={!!budgetError}
              placeholder="Custom amount — leave empty for no limit"
              className={`w-full rounded-xl border px-2.5 py-2 text-xs text-[#2B2321] outline-none transition focus:border-[#2B2321] focus:ring-2 focus:ring-[#F4DC6B] ${
                budgetError
                  ? "border-[#B43B2E] bg-[#FCECE9]/40"
                  : "border-[#E6DDD0] bg-[#FFFDF8]"
              }`}
            />
            {budgetError ? (
              <p role="alert" className="text-[11px] font-medium text-[#B43B2E]">
                {budgetError}
              </p>
            ) : (
              <p className="text-[11px] text-[#6C5F5A]">
                Leave empty for no limit. Suggestions prioritize dishes within
                this budget first.
              </p>
            )}
          </div>

          {/* Allergies */}
          <div className="space-y-1.5">
            <span className="block font-bold text-[#2B2321]">
              Allergies (hard-blocked)
            </span>
            <div className="flex flex-wrap gap-1.5">
              {DATASET_ALLERGENS.map((a) => {
                const active =
                  selectedAllergens.includes(a) ||
                  liveAllergenParse.matched.includes(a);
                return (
                  <button
                    key={a}
                    type="button"
                    onClick={() => toggleAllergen(a)}
                    className={`rounded-full border px-2.5 py-1 text-[11px] font-semibold transition ${
                      active
                        ? "border-[#2B2321] bg-[#2B2321] text-[#FAF6EE]"
                        : "border-[#E6DDD0] bg-[#FAF6EE] text-[#2B2321]"
                    }`}
                  >
                    {a}
                  </button>
                );
              })}
            </div>
            {customPersistedAllergens.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5">
                {customPersistedAllergens.map((a) => (
                  <button
                    key={a}
                    type="button"
                    onClick={() => removeCustomAllergen(a)}
                    title={`Remove untracked allergen ${a}`}
                    className="inline-flex items-center gap-1 rounded-full border border-[#8A5A00] bg-[#FBF2C4] px-2.5 py-1 text-[11px] font-semibold text-[#2B2321] transition hover:bg-[#F4DC6B]"
                  >
                    <span>{a}</span>
                    <span aria-hidden="true">×</span>
                  </button>
                ))}
              </div>
            )}
            <input
              id="pref-allergen-text"
              type="text"
              value={allergenText}
              onChange={(e) => setAllergenText(e.target.value)}
              placeholder="Other allergies (e.g. milk, prawns, almonds)"
              className="w-full rounded-xl border border-[#E6DDD0] bg-[#FFFDF8] px-2.5 py-2 text-xs text-[#2B2321] outline-none focus:border-[#2B2321] focus:ring-2 focus:ring-[#F4DC6B]"
            />
            {liveAllergenParse.mappedFromText.length > 0 && (
              <p className="text-[11px] font-medium text-[#246A47]">
                Mapped:{" "}
                {liveAllergenParse.mappedFromText
                  .map((m) => `${m.input} → ${m.mappedTo}`)
                  .join(", ")}
              </p>
            )}
            {liveAllergenParse.unmatched.length > 0 && (
              <div
                role="alert"
                className="flex items-start gap-1.5 rounded-2xl border border-[#E6C84F] bg-[#FBF2C4] px-3 py-2 text-[11px] text-[#2B2321]"
              >
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#8A5A00]" />
                <span>
                  We cannot guarantee safety for:{" "}
                  <strong>{liveAllergenParse.unmatched.join(", ")}</strong>. Our
                  menu dataset only tracks{" "}
                  {DATASET_ALLERGENS.join(", ")}. Dish recommendations and
                  ordering are blocked while untracked allergens are active —
                  click an untracked allergen tag above and save to remove it.
                </span>
              </div>
            )}
          </div>

          {/* Don't recommend */}
          <div className="space-y-1">
            <label
              htmlFor="pref-disliked"
              className="block font-bold text-[#2B2321]"
            >
              Don&apos;t recommend
            </label>
            <input
              id="pref-disliked"
              type="text"
              value={dislikedText}
              onChange={(e) => setDislikedText(e.target.value)}
              placeholder="e.g. mushroom, paneer"
              className="w-full rounded-xl border border-[#E6DDD0] bg-[#FFFDF8] px-2.5 py-2 text-xs text-[#2B2321] outline-none focus:border-[#2B2321] focus:ring-2 focus:ring-[#F4DC6B]"
            />
            <p className="text-[11px] text-[#6C5F5A]">
              Name-based filtering only — not an allergy guarantee. Dishes whose
              name contains these words are hidden and blocked.
            </p>
          </div>

          {warnings.length > 0 && (
            <div
              role="alert"
              className="space-y-1 rounded-2xl border border-[#E6C84F] bg-[#FBF2C4] px-3 py-2 text-[11px] text-[#2B2321]"
            >
              {warnings.map((w, i) => (
                <p key={i}>{w}</p>
              ))}
            </div>
          )}

          {savedNotice && (
            <div className="flex items-center gap-1.5 rounded-xl bg-[#EAF6EE] px-3 py-1.5 text-[11px] font-semibold text-[#246A47]">
              <CheckCircle2 className="h-3.5 w-3.5" />
              <span>{savedNotice}</span>
            </div>
          )}

          {error && (
            <div
              role="alert"
              className="rounded-xl bg-[#FCECE9] px-3 py-1.5 text-[11px] font-medium text-[#B43B2E]"
            >
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={saving}
            className="btn-lift w-full rounded-full bg-[#2B2321] py-2.5 text-xs font-bold text-[#FAF6EE] hover:bg-[#3F3431] disabled:cursor-not-allowed disabled:opacity-50"
          >
            {saving ? "Saving preferences..." : "Save preferences"}
          </button>
        </form>
      )}
    </div>
  );
}
