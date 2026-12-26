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
    setSelectedAllergens(profile.allergens || []);
    setDislikedText((profile.disliked_foods || []).join(", "));
  }, [profile]);

  const liveAllergenParse = useMemo(
    () => parseAllergenInput(selectedAllergens, allergenText),
    [selectedAllergens, allergenText]
  );

  function toggleAllergen(allergen: string) {
    setSelectedAllergens((prev) =>
      prev.includes(allergen)
        ? prev.filter((a) => a !== allergen)
        : [...prev, allergen]
    );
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
    setSaving(true);
    setError(null);
    setSavedNotice(null);
    setWarnings([]);

    try {
      const payload: Parameters<typeof updateProfile>[0] = {
        city,
        address: address.trim(),
        diet,
        allergens: selectedAllergens,
        allergen_text: allergenText,
        disliked_foods: parseDislikedFoods(dislikedText),
        preferences_configured: true,
      };
      if (coords) {
        payload.lat = coords.lat;
        payload.lng = coords.lng;
      }

      const res = await updateProfile(payload);
      setSelectedAllergens(res.allergens);
      setDislikedText(res.disliked_foods.join(", "));
      // Keep any unmatched allergens visible in the text box; clear mapped ones cleanly.
      setAllergenText(res.unmatched_allergens.join(", "));
      setWarnings(res.warnings || []);
      setSavedNotice("Preferences saved.");
      onSaved(res);
      // Collapse neatly once saved if there are no safety warnings needing attention.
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
    <div className="rounded-2xl border border-slate-200 bg-white shadow-sm">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="flex w-full items-center justify-between px-4 py-3 text-left"
      >
        <div className="flex items-center gap-2">
          <SlidersHorizontal className="h-4 w-4 text-orange-600" />
          <div>
            <h2 className="text-sm font-semibold text-slate-900">
              My Food Preferences
            </h2>
            {!open && (
              <p className="text-[11px] text-slate-500">
                {profile.city} · {profile.diet}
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
        <div className="flex items-center gap-1 text-xs font-medium text-orange-600">
          <span>{open ? "Hide" : "Edit"}</span>
          {open ? (
            <ChevronUp className="h-4 w-4" />
          ) : (
            <ChevronDown className="h-4 w-4" />
          )}
        </div>
      </button>

      {open && (
        <form
          onSubmit={handleSave}
          className="space-y-3.5 border-t border-slate-100 px-4 py-3.5 text-xs"
        >
          {!profile.preferences_configured && (
            <p className="rounded-lg bg-orange-50 px-2.5 py-2 text-[11px] text-orange-900">
              Confirm your location, diet, and allergies before your first chat.
              You can edit these anytime.
            </p>
          )}

          {/* Location */}
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <label
                htmlFor="pref-city"
                className="font-semibold text-slate-700"
              >
                Location
              </label>
              <button
                type="button"
                disabled={locating}
                onClick={handleUseCurrentLocation}
                className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[11px] font-medium text-slate-700 hover:border-orange-300 hover:text-orange-700 disabled:opacity-50"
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
                className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs"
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
                className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs outline-none focus:border-orange-500"
              />
            </div>
            {locationNote && (
              <p className="text-[11px] text-slate-500">{locationNote}</p>
            )}
          </div>

          {/* Diet */}
          <div>
            <span className="mb-1.5 block font-semibold text-slate-700">
              Diet
            </span>
            <div className="grid grid-cols-4 gap-1.5">
              {DIET_OPTIONS.map((opt) => {
                const active = diet === opt.value;
                return (
                  <button
                    key={opt.value}
                    type="button"
                    onClick={() => setDiet(opt.value)}
                    className={`rounded-lg border px-2 py-1.5 text-center text-[11px] font-medium transition ${
                      active
                        ? "border-emerald-400 bg-emerald-100 text-emerald-900"
                        : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50"
                    }`}
                  >
                    {opt.label}
                  </button>
                );
              })}
            </div>
          </div>

          {/* Allergies */}
          <div className="space-y-1.5">
            <span className="block font-semibold text-slate-700">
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
                    className={`rounded-full border px-2.5 py-1 text-[11px] font-medium ${
                      active
                        ? "border-rose-300 bg-rose-100 text-rose-800"
                        : "border-slate-200 bg-white text-slate-600"
                    }`}
                  >
                    {a}
                  </button>
                );
              })}
            </div>
            <input
              id="pref-allergen-text"
              type="text"
              value={allergenText}
              onChange={(e) => setAllergenText(e.target.value)}
              placeholder="Other allergies (e.g. milk, prawns, almonds)"
              className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs outline-none focus:border-orange-500"
            />
            {liveAllergenParse.mappedFromText.length > 0 && (
              <p className="text-[11px] text-emerald-700">
                Mapped:{" "}
                {liveAllergenParse.mappedFromText
                  .map((m) => `${m.input} → ${m.mappedTo}`)
                  .join(", ")}
              </p>
            )}
            {liveAllergenParse.unmatched.length > 0 && (
              <div
                role="alert"
                className="flex items-start gap-1.5 rounded-lg border border-amber-300 bg-amber-50 px-2.5 py-2 text-[11px] text-amber-900"
              >
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
                <span>
                  We cannot guarantee safety for:{" "}
                  <strong>{liveAllergenParse.unmatched.join(", ")}</strong>. Our
                  menu dataset only tracks{" "}
                  {DATASET_ALLERGENS.join(", ")}.
                </span>
              </div>
            )}
          </div>

          {/* Don't recommend */}
          <div className="space-y-1">
            <label
              htmlFor="pref-disliked"
              className="block font-semibold text-slate-700"
            >
              Don&apos;t recommend
            </label>
            <input
              id="pref-disliked"
              type="text"
              value={dislikedText}
              onChange={(e) => setDislikedText(e.target.value)}
              placeholder="e.g. mushroom, paneer"
              className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs outline-none focus:border-orange-500"
            />
            <p className="text-[11px] text-slate-500">
              Name-based filtering only — not an allergy guarantee. Dishes whose
              name contains these words are hidden and blocked.
            </p>
          </div>

          {warnings.length > 0 && (
            <div
              role="alert"
              className="space-y-1 rounded-lg border border-amber-300 bg-amber-50 px-2.5 py-2 text-[11px] text-amber-900"
            >
              {warnings.map((w, i) => (
                <p key={i}>{w}</p>
              ))}
            </div>
          )}

          {savedNotice && (
            <div className="flex items-center gap-1.5 rounded-lg bg-emerald-50 px-2.5 py-1.5 text-[11px] font-medium text-emerald-800">
              <CheckCircle2 className="h-3.5 w-3.5" />
              <span>{savedNotice}</span>
            </div>
          )}

          {error && (
            <div
              role="alert"
              className="rounded-lg bg-rose-50 px-2.5 py-1.5 text-[11px] text-rose-700"
            >
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={saving}
            className="w-full rounded-xl bg-slate-900 py-2 text-xs font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {saving ? "Saving preferences..." : "Save preferences"}
          </button>
        </form>
      )}
    </div>
  );
}
