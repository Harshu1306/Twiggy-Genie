"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Sparkles } from "lucide-react";
import { createDemoEvalToken, login, setStoredToken } from "@/lib/api";
import { CITIES, KNOWN_ALLERGENS, type DietType } from "@/lib/types";

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [demoCity, setDemoCity] = useState<string>("Bengaluru");
  const [demoDiet, setDemoDiet] = useState<DietType>("veg");
  const [demoAllergens, setDemoAllergens] = useState<string[]>(["peanut"]);
  const [demoBudget, setDemoBudget] = useState("500");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const res = await login({ email, password });
      setStoredToken(res.token);
      router.push("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setLoading(false);
    }
  }

  async function handleInstantDemo() {
    setLoading(true);
    setError(null);
    try {
      const res = await createDemoEvalToken({
        city: demoCity,
        diet: demoDiet,
        allergens: demoAllergens,
        budget: demoBudget ? Number(demoBudget) : null,
      });
      setStoredToken(res.token);
      router.push("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create demo user");
    } finally {
      setLoading(false);
    }
  }

  function toggleAllergen(a: string) {
    setDemoAllergens((prev) =>
      prev.includes(a) ? prev.filter((x) => x !== a) : [...prev, a]
    );
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50 px-4 py-10">
      <div className="grid w-full max-w-4xl gap-6 md:grid-cols-2">
        {/* Email / Password Login */}
        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="flex items-center gap-2">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-orange-600 text-white">
              <Sparkles className="h-4 w-4" />
            </div>
            <div>
              <h1 className="text-lg font-bold text-slate-900">Twiggy Genie</h1>
              <p className="text-xs text-slate-500">Sign in to your account</p>
            </div>
          </div>

          <form onSubmit={handleLogin} className="mt-6 space-y-4">
            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-700">
                Email
              </label>
              <input
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm outline-none focus:border-orange-500"
                placeholder="you@example.com"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-slate-700">
                Password
              </label>
              <input
                type="password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm outline-none focus:border-orange-500"
                placeholder="••••••••"
              />
            </div>

            {error && (
              <div className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700">
                {error}
              </div>
            )}

            <button
              type="submit"
              disabled={loading}
              className="w-full rounded-xl bg-slate-900 py-2.5 text-sm font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
            >
              {loading ? "Signing in..." : "Log in"}
            </button>
          </form>

          <p className="mt-4 text-center text-xs text-slate-500">
            New to Twiggy?{" "}
            <Link
              href="/signup"
              className="font-semibold text-orange-600 hover:underline"
            >
              Create an account
            </Link>
          </p>
        </div>

        {/* Instant Eval/Demo Account */}
        <div className="rounded-2xl border border-orange-200 bg-gradient-to-br from-orange-50/70 to-white p-6 shadow-sm">
          <h2 className="text-sm font-bold text-slate-900">
            Instant Demo / Eval Profile
          </h2>
          <p className="mt-1 text-xs text-slate-600">
            Uses <code className="rounded bg-white px-1">POST /api/eval/token</code>{" "}
            to spin up a fresh isolated user & MCP bearer token.
          </p>

          <div className="mt-4 space-y-3 text-xs">
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="mb-1 block font-semibold text-slate-700">
                  City
                </label>
                <select
                  value={demoCity}
                  onChange={(e) => setDemoCity(e.target.value)}
                  className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-2"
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
                  Diet
                </label>
                <select
                  value={demoDiet}
                  onChange={(e) => setDemoDiet(e.target.value as DietType)}
                  className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-2"
                >
                  <option value="veg">Veg</option>
                  <option value="jain">Jain</option>
                  <option value="eggetarian">Eggetarian</option>
                  <option value="nonveg">Non-Veg</option>
                </select>
              </div>
            </div>

            <div>
              <label className="mb-1 block font-semibold text-slate-700">
                Default Budget (₹, optional)
              </label>
              <input
                type="number"
                min={50}
                value={demoBudget}
                onChange={(e) => setDemoBudget(e.target.value)}
                className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-2"
                placeholder="500"
              />
            </div>

            <div>
              <label className="mb-1.5 block font-semibold text-slate-700">
                Allergens
              </label>
              <div className="flex flex-wrap gap-1.5">
                {KNOWN_ALLERGENS.map((a) => {
                  const active = demoAllergens.includes(a);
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

            <button
              type="button"
              disabled={loading}
              onClick={handleInstantDemo}
              className="mt-2 w-full rounded-xl bg-orange-600 py-2.5 text-sm font-semibold text-white hover:bg-orange-700 disabled:opacity-50"
            >
              Launch Fresh Demo Session
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
