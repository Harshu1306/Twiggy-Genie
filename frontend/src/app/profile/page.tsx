"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowLeft,
  Copy,
  KeyRound,
  Plus,
  Trash2,
} from "lucide-react";
import {
  API_BASE_URL,
  clearStoredToken,
  createToken,
  getProfile,
  getStoredToken,
  listTokens,
  revokeToken,
  updateProfile,
} from "@/lib/api";
import { validateOptionalWholeBudget } from "@/lib/validation";
import {
  CITIES,
  KNOWN_ALLERGENS,
  type ApiTokenInfo,
  type DietType,
  type UserProfile,
} from "@/lib/types";

export default function ProfilePage() {
  const router = useRouter();
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [tokens, setTokens] = useState<ApiTokenInfo[]>([]);
  const [name, setName] = useState("");
  const [city, setCity] = useState("Bengaluru");
  const [address, setAddress] = useState("");
  const [diet, setDiet] = useState<DietType>("nonveg");
  const [allergens, setAllergens] = useState<string[]>([]);
  const [allergenText, setAllergenText] = useState("");
  const [warnings, setWarnings] = useState<string[]>([]);
  const [defaultBudget, setDefaultBudget] = useState("");
  const [saving, setSaving] = useState(false);
  const [savedMsg, setSavedMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [newTokenLabel, setNewTokenLabel] = useState("claude-desktop");
  const [createdToken, setCreatedToken] = useState<string | null>(null);

  useEffect(() => {
    if (!getStoredToken()) {
      router.replace("/login");
      return;
    }
    Promise.all([getProfile(), listTokens()])
      .then(([p, t]) => {
        setProfile(p);
        setName(p.name);
        setCity(p.city);
        setAddress(p.address);
        setDiet(p.diet);
        setAllergens(p.allergens);
        setDefaultBudget(p.default_budget ? String(p.default_budget) : "");
        setTokens(t);
      })
      .catch(() => {
        clearStoredToken();
        router.replace("/login");
      });
  }, [router]);

  function toggleAllergen(a: string) {
    setAllergens((prev) =>
      prev.includes(a) ? prev.filter((x) => x !== a) : [...prev, a]
    );
  }

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    setSaving(true);
    setSavedMsg(null);
    setWarnings([]);
    setError(null);
    const budgetCheck = validateOptionalWholeBudget(defaultBudget);
    if (budgetCheck.error) {
      setError(budgetCheck.error);
      setSaving(false);
      return;
    }
    try {
      const updated = await updateProfile({
        name,
        city,
        address,
        diet,
        allergens,
        allergen_text: allergenText,
        default_budget: budgetCheck.value ?? undefined,
        clear_default_budget: budgetCheck.value === null,
      });
      setProfile(updated);
      setAllergens(updated.allergens);
      setAllergenText("");
      setWarnings(updated.warnings || []);
      setSavedMsg("Profile saved (pending confirmations invalidated).");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save profile");
    } finally {
      setSaving(false);
    }
  }

  async function handleCreateToken() {
    setError(null);
    try {
      const created = await createToken(newTokenLabel || "mcp-client");
      setCreatedToken(created.token);
      setTokens(await listTokens());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create token");
    }
  }

  async function handleRevoke(id: string) {
    await revokeToken(id);
    setTokens(await listTokens());
  }

  if (!profile) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#FAF6EE] text-sm font-medium text-[#6C5F5A]">
        Loading profile...
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-[#FAF6EE]">
      <div className="h-1.5 w-full bg-[#F4DC6B]" />
      <div className="mx-auto max-w-4xl px-4 py-8">
        <div className="mb-6 flex items-center justify-between">
          <Link
            href="/"
            className="inline-flex items-center gap-1.5 rounded-full border border-[#E6DDD0] bg-white px-3.5 py-1.5 text-sm font-bold text-[#2B2321] shadow-xs transition hover:bg-[#FBF2C4]"
          >
            <ArrowLeft className="h-4 w-4" />
            Back to Twiggy Genie
          </Link>
          <span className="rounded-full bg-white px-3 py-1 text-xs font-semibold text-[#6C5F5A] ring-1 ring-[#E6DDD0]">
            Profile version #{profile.profile_version}
          </span>
        </div>

        <div className="grid gap-6 md:grid-cols-2">
          {/* Profile Form */}
          <form
            onSubmit={handleSave}
            className="space-y-4 rounded-3xl border border-[#E6DDD0] bg-white p-6 shadow-xs"
          >
            <h1 className="font-display text-lg font-extrabold text-[#2B2321]">
              Delivery &amp; Dietary Profile
            </h1>

            <div className="space-y-3 text-xs">
              <div>
                <label className="mb-1 block font-bold text-[#2B2321]">
                  Name
                </label>
                <input
                  type="text"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  className="w-full rounded-2xl border border-[#E6DDD0] bg-[#FFFDF8] px-3.5 py-2.5 text-sm text-[#2B2321] outline-none focus:border-[#2B2321] focus:ring-2 focus:ring-[#F4DC6B]"
                />
              </div>

              <div>
                <label className="mb-1 block font-bold text-[#2B2321]">
                  City
                </label>
                <select
                  value={city}
                  onChange={(e) => setCity(e.target.value)}
                  className="w-full rounded-2xl border border-[#E6DDD0] bg-[#FFFDF8] px-3.5 py-2.5 text-sm text-[#2B2321]"
                >
                  {CITIES.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="mb-1 block font-bold text-[#2B2321]">
                  Delivery Address
                </label>
                <input
                  type="text"
                  value={address}
                  onChange={(e) => setAddress(e.target.value)}
                  className="w-full rounded-2xl border border-[#E6DDD0] bg-[#FFFDF8] px-3.5 py-2.5 text-sm text-[#2B2321] outline-none focus:border-[#2B2321] focus:ring-2 focus:ring-[#F4DC6B]"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block font-bold text-[#2B2321]">
                    Diet
                  </label>
                  <select
                    value={diet}
                    onChange={(e) => setDiet(e.target.value as DietType)}
                    className="w-full rounded-2xl border border-[#E6DDD0] bg-[#FFFDF8] px-3 py-2.5 text-sm text-[#2B2321]"
                  >
                    <option value="veg">Veg</option>
                    <option value="jain">Jain</option>
                    <option value="eggetarian">Eggetarian</option>
                    <option value="nonveg">Non-Veg</option>
                  </select>
                </div>
                <div>
                  <label className="mb-1 block font-bold text-[#2B2321]">
                    Default Budget (₹)
                  </label>
                  <input
                    type="number"
                    min={1}
                    value={defaultBudget}
                    onChange={(e) => setDefaultBudget(e.target.value)}
                    className="w-full rounded-2xl border border-[#E6DDD0] bg-[#FFFDF8] px-3 py-2.5 text-sm text-[#2B2321] outline-none focus:border-[#2B2321] focus:ring-2 focus:ring-[#F4DC6B]"
                    placeholder="None"
                  />
                </div>
              </div>

              <div className="space-y-2">
                <label className="block font-bold text-[#2B2321]">
                  Allergens (hard-blocked in code)
                </label>
                <div className="flex flex-wrap gap-1.5">
                  {KNOWN_ALLERGENS.map((a) => {
                    const active = allergens.includes(a);
                    return (
                      <button
                        key={a}
                        type="button"
                        onClick={() => toggleAllergen(a)}
                        className={`rounded-full border px-3 py-1 text-[11px] font-semibold transition ${
                          active
                            ? "border-[#2B2321] bg-[#2B2321] text-[#FAF6EE]"
                            : "border-[#E6DDD0] bg-[#FAF6EE] text-[#2B2321]"
                        }`}
                      >
                        {a}
                      </button>
                    );
                  })}
                  {allergens
                    .filter(
                      (a) => !(KNOWN_ALLERGENS as readonly string[]).includes(a)
                    )
                    .map((a) => (
                      <button
                        key={a}
                        type="button"
                        onClick={() => toggleAllergen(a)}
                        title={`Remove untracked allergen ${a}`}
                        className="inline-flex items-center gap-1 rounded-full border border-[#8A5A00] bg-[#FBF2C4] px-3 py-1 text-[11px] font-semibold text-[#2B2321] transition hover:bg-[#F4DC6B]"
                      >
                        <span>{a}</span>
                        <span aria-hidden="true">×</span>
                      </button>
                    ))}
                </div>
                <input
                  type="text"
                  value={allergenText}
                  onChange={(e) => setAllergenText(e.target.value)}
                  placeholder="Other allergies (e.g. sesame, mustard)"
                  className="w-full rounded-2xl border border-[#E6DDD0] bg-[#FFFDF8] px-3.5 py-2 text-xs text-[#2B2321] outline-none focus:border-[#2B2321] focus:ring-2 focus:ring-[#F4DC6B]"
                />
                {allergens.some(
                  (a) => !(KNOWN_ALLERGENS as readonly string[]).includes(a)
                ) && (
                  <div
                    role="alert"
                    className="flex items-start gap-1.5 rounded-2xl border border-[#E6C84F] bg-[#FBF2C4] px-3 py-2 text-[11px] text-[#2B2321]"
                  >
                    <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[#8A5A00]" />
                    <span>
                      We cannot guarantee safety for:{" "}
                      <strong>
                        {allergens
                          .filter(
                            (a) =>
                              !(KNOWN_ALLERGENS as readonly string[]).includes(
                                a
                              )
                          )
                          .join(", ")}
                      </strong>
                      . Ordering is blocked until untracked allergens are
                      removed (click a tag above and save).
                    </span>
                  </div>
                )}
              </div>
            </div>

            {warnings.length > 0 && (
              <div
                role="alert"
                className="space-y-1 rounded-2xl border border-[#E6C84F] bg-[#FBF2C4] px-3.5 py-2 text-xs text-[#2B2321]"
              >
                {warnings.map((w, i) => (
                  <p key={i}>{w}</p>
                ))}
              </div>
            )}

            {savedMsg && (
              <div className="rounded-2xl bg-[#EAF6EE] px-3.5 py-2 text-xs font-semibold text-[#246A47]">
                {savedMsg}
              </div>
            )}
            {error && (
              <div className="rounded-2xl bg-[#FCECE9] px-3.5 py-2 text-xs font-medium text-[#B43B2E]">
                {error}
              </div>
            )}

            <button
              type="submit"
              disabled={saving}
              className="btn-lift w-full rounded-full bg-[#2B2321] py-3 text-sm font-bold text-[#FAF6EE] hover:bg-[#3F3431] disabled:opacity-50"
            >
              {saving ? "Saving..." : "Save Profile"}
            </button>
          </form>

          {/* MCP Bearer Tokens */}
          <div className="space-y-4 rounded-3xl border border-[#E6DDD0] bg-white p-6 shadow-xs">
            <div className="flex items-center gap-2">
              <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-[#F4DC6B] text-[#2B2321]">
                <KeyRound className="h-4 w-4" />
              </span>
              <h2 className="font-display text-lg font-extrabold text-[#2B2321]">
                MCP Bearer Tokens
              </h2>
            </div>
            <p className="text-xs leading-relaxed text-[#6C5F5A]">
              Connect Claude Desktop, Cursor, or MCP Inspector to{" "}
              <code className="rounded-lg bg-[#FAF6EE] px-1.5 py-0.5 font-semibold text-[#2B2321]">
                {API_BASE_URL}/mcp
              </code>{" "}
              using a personal bearer token.
            </p>

            <div className="flex gap-2">
              <input
                type="text"
                value={newTokenLabel}
                onChange={(e) => setNewTokenLabel(e.target.value)}
                className="flex-1 rounded-2xl border border-[#E6DDD0] bg-[#FFFDF8] px-3.5 py-2 text-xs text-[#2B2321] outline-none focus:border-[#2B2321]"
                placeholder="Token label (e.g. cursor)"
              />
              <button
                type="button"
                onClick={handleCreateToken}
                className="btn-lift inline-flex items-center gap-1 rounded-full bg-[#2B2321] px-4 py-2 text-xs font-bold text-[#FAF6EE] hover:bg-[#3F3431]"
              >
                <Plus className="h-3.5 w-3.5" />
                Generate
              </button>
            </div>

            {createdToken && (
              <div className="rounded-2xl border border-[#246A47]/25 bg-[#EAF6EE] p-3.5 text-xs">
                <div className="font-bold text-[#246A47]">
                  Copy your new token (shown once):
                </div>
                <div className="mt-1.5 flex items-center justify-between gap-2 rounded-xl bg-white px-2.5 py-2 font-mono text-[11px] text-[#2B2321]">
                  <span className="truncate">{createdToken}</span>
                  <button
                    type="button"
                    onClick={() => navigator.clipboard.writeText(createdToken)}
                    className="shrink-0 text-[#246A47] hover:text-[#2B2321]"
                  >
                    <Copy className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            )}

            <ul className="divide-y divide-[#E6DDD0] text-xs">
              {tokens.map((t) => (
                <li
                  key={t.id}
                  className="flex items-center justify-between py-2.5"
                >
                  <div>
                    <div className="font-bold text-[#2B2321]">{t.label}</div>
                    <div className="text-[11px] text-[#8A7B74]">
                      {t.revoked_at ? "Revoked" : "Active"} ·{" "}
                      {new Date(t.created_at).toLocaleString()}
                    </div>
                  </div>
                  {!t.revoked_at && (
                    <button
                      type="button"
                      onClick={() => handleRevoke(t.id)}
                      className="rounded-xl p-1.5 text-[#B43B2E] hover:bg-[#FCECE9]"
                      title="Revoke token"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  )}
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>
    </div>
  );
}
