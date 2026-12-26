"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { ArrowLeft, Copy, KeyRound, Plus, Trash2 } from "lucide-react";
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
        default_budget: budgetCheck.value ?? undefined,
        clear_default_budget: budgetCheck.value === null,
      });
      setProfile(updated);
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
      <div className="flex min-h-screen items-center justify-center text-sm text-slate-500">
        Loading profile...
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-4xl px-4 py-8">
      <div className="mb-6 flex items-center justify-between">
        <Link
          href="/"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-slate-600 hover:text-slate-900"
        >
          <ArrowLeft className="h-4 w-4" />
          Back to Twiggy Genie
        </Link>
        <span className="text-xs text-slate-400">
          Profile version #{profile.profile_version}
        </span>
      </div>

      <div className="grid gap-6 md:grid-cols-2">
        {/* Profile Form */}
        <form
          onSubmit={handleSave}
          className="space-y-4 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm"
        >
          <h1 className="text-base font-bold text-slate-900">
            Delivery & Dietary Profile
          </h1>

          <div className="space-y-3 text-xs">
            <div>
              <label className="mb-1 block font-semibold text-slate-700">
                Name
              </label>
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm"
              />
            </div>

            <div>
              <label className="mb-1 block font-semibold text-slate-700">
                City
              </label>
              <select
                value={city}
                onChange={(e) => setCity(e.target.value)}
                className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm"
              >
                {CITIES.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="mb-1 block font-semibold text-slate-700">
                Delivery Address
              </label>
              <input
                type="text"
                value={address}
                onChange={(e) => setAddress(e.target.value)}
                className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm"
              />
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="mb-1 block font-semibold text-slate-700">
                  Diet
                </label>
                <select
                  value={diet}
                  onChange={(e) => setDiet(e.target.value as DietType)}
                  className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-sm"
                >
                  <option value="veg">Veg</option>
                  <option value="jain">Jain</option>
                  <option value="eggetarian">Eggetarian</option>
                  <option value="nonveg">Non-Veg</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block font-semibold text-slate-700">
                  Default Budget (₹)
                </label>
                <input
                  type="number"
                  min={50}
                  value={defaultBudget}
                  onChange={(e) => setDefaultBudget(e.target.value)}
                  className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm"
                  placeholder="None"
                />
              </div>
            </div>

            <div>
              <label className="mb-1.5 block font-semibold text-slate-700">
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
            </div>
          </div>

          {savedMsg && (
            <div className="rounded-lg bg-emerald-50 px-3 py-2 text-xs text-emerald-700">
              {savedMsg}
            </div>
          )}
          {error && (
            <div className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={saving}
            className="w-full rounded-xl bg-orange-600 py-2.5 text-sm font-semibold text-white hover:bg-orange-700 disabled:opacity-50"
          >
            {saving ? "Saving..." : "Save Profile"}
          </button>
        </form>

        {/* MCP Bearer Tokens */}
        <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="flex items-center gap-2">
            <KeyRound className="h-4 w-4 text-orange-600" />
            <h2 className="text-base font-bold text-slate-900">
              MCP Bearer Tokens
            </h2>
          </div>
          <p className="text-xs text-slate-500">
            Connect Claude Desktop, Cursor, or MCP Inspector to{" "}
            <code className="rounded bg-slate-100 px-1 py-0.5">
              {API_BASE_URL}/mcp
            </code>{" "}
            using a personal bearer token.
          </p>

          <div className="flex gap-2">
            <input
              type="text"
              value={newTokenLabel}
              onChange={(e) => setNewTokenLabel(e.target.value)}
              className="flex-1 rounded-xl border border-slate-200 px-3 py-2 text-xs"
              placeholder="Token label (e.g. cursor)"
            />
            <button
              type="button"
              onClick={handleCreateToken}
              className="inline-flex items-center gap-1 rounded-xl bg-slate-900 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-800"
            >
              <Plus className="h-3.5 w-3.5" />
              Generate
            </button>
          </div>

          {createdToken && (
            <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-xs">
              <div className="font-semibold text-emerald-900">
                Copy your new token (shown once):
              </div>
              <div className="mt-1 flex items-center justify-between gap-2 rounded bg-white px-2 py-1.5 font-mono text-[11px] text-slate-800">
                <span className="truncate">{createdToken}</span>
                <button
                  type="button"
                  onClick={() => navigator.clipboard.writeText(createdToken)}
                  className="shrink-0 text-emerald-700 hover:text-emerald-900"
                >
                  <Copy className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          )}

          <ul className="divide-y divide-slate-100 text-xs">
            {tokens.map((t) => (
              <li
                key={t.id}
                className="flex items-center justify-between py-2"
              >
                <div>
                  <div className="font-semibold text-slate-800">{t.label}</div>
                  <div className="text-[11px] text-slate-400">
                    {t.revoked_at ? "Revoked" : "Active"} ·{" "}
                    {new Date(t.created_at).toLocaleString()}
                  </div>
                </div>
                {!t.revoked_at && (
                  <button
                    type="button"
                    onClick={() => handleRevoke(t.id)}
                    className="rounded p-1 text-rose-600 hover:bg-rose-50"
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
  );
}
