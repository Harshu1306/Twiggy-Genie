"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { ChevronDown, ChevronUp, Eye, EyeOff, Sparkles } from "lucide-react";
import { ApiError, createDemoEvalToken, login, setStoredToken } from "@/lib/api";
import { CITIES, KNOWN_ALLERGENS, type DietType } from "@/lib/types";
import {
  type LoginFieldErrors,
  validateLoginForm,
  validateOptionalWholeBudget,
} from "@/lib/validation";

export default function LoginPage() {
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<LoginFieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [submittingLogin, setSubmittingLogin] = useState(false);

  const [showDemo, setShowDemo] = useState(false);
  const [demoCity, setDemoCity] = useState<string>("Bengaluru");
  const [demoDiet, setDemoDiet] = useState<DietType>("veg");
  const [demoAllergens, setDemoAllergens] = useState<string[]>(["peanut"]);
  const [demoBudget, setDemoBudget] = useState("");
  const [demoBudgetError, setDemoBudgetError] = useState<string | null>(null);
  const [demoError, setDemoError] = useState<string | null>(null);
  const [submittingDemo, setSubmittingDemo] = useState(false);

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault();
    setFormError(null);

    const errors = validateLoginForm(email, password);
    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) {
      return;
    }

    setSubmittingLogin(true);
    try {
      const res = await login({ email: email.trim(), password });
      setStoredToken(res.token);
      router.push("/");
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setFormError("Incorrect email or password");
      } else {
        setFormError(
          err instanceof Error ? err.message : "Unable to log in right now."
        );
      }
    } finally {
      setSubmittingLogin(false);
    }
  }

  async function handleDemoSubmit(e: React.FormEvent) {
    e.preventDefault();
    setDemoError(null);

    const budgetCheck = validateOptionalWholeBudget(demoBudget);
    setDemoBudgetError(budgetCheck.error);
    if (budgetCheck.error) {
      return;
    }

    setSubmittingDemo(true);
    try {
      const res = await createDemoEvalToken({
        city: demoCity,
        diet: demoDiet,
        allergens: demoAllergens,
        budget: budgetCheck.value,
      });
      setStoredToken(res.token);
      router.push("/");
    } catch (err) {
      setDemoError(
        err instanceof Error ? err.message : "Unable to start demo session."
      );
    } finally {
      setSubmittingDemo(false);
    }
  }

  function toggleAllergen(a: string) {
    setDemoAllergens((prev) =>
      prev.includes(a) ? prev.filter((x) => x !== a) : [...prev, a]
    );
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50 px-4 py-10">
      <div className="w-full max-w-md space-y-4">
        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-orange-600 text-white">
              <Sparkles className="h-4 w-4" />
            </div>
            <div>
              <h1 className="text-lg font-bold text-slate-900">Twiggy Genie</h1>
              <p className="text-xs text-slate-500">Sign in to your account</p>
            </div>
          </div>

          <form onSubmit={handleLogin} noValidate className="mt-6 space-y-4">
            <div>
              <label
                htmlFor="login-email"
                className="mb-1 block text-xs font-semibold text-slate-700"
              >
                Email
              </label>
              <input
                id="login-email"
                type="email"
                autoComplete="email"
                value={email}
                onChange={(e) => {
                  setEmail(e.target.value);
                  if (fieldErrors.email) {
                    setFieldErrors((prev) => ({ ...prev, email: undefined }));
                  }
                }}
                aria-invalid={!!fieldErrors.email}
                className={`w-full rounded-xl border px-3 py-2 text-sm outline-none focus:border-orange-500 ${
                  fieldErrors.email ? "border-rose-400 bg-rose-50/30" : "border-slate-200"
                }`}
                placeholder="you@example.com"
              />
              {fieldErrors.email && (
                <p role="alert" className="mt-1 text-xs text-rose-600">
                  {fieldErrors.email}
                </p>
              )}
            </div>

            <div>
              <label
                htmlFor="login-password"
                className="mb-1 block text-xs font-semibold text-slate-700"
              >
                Password
              </label>
              <div className="relative">
                <input
                  id="login-password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => {
                    setPassword(e.target.value);
                    if (fieldErrors.password) {
                      setFieldErrors((prev) => ({
                        ...prev,
                        password: undefined,
                      }));
                    }
                  }}
                  aria-invalid={!!fieldErrors.password}
                  className={`w-full rounded-xl border py-2 pl-3 pr-10 text-sm outline-none focus:border-orange-500 ${
                    fieldErrors.password
                      ? "border-rose-400 bg-rose-50/30"
                      : "border-slate-200"
                  }`}
                  placeholder="Enter your password"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((v) => !v)}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  aria-pressed={showPassword}
                  className="absolute right-1.5 top-1/2 -translate-y-1/2 rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800 focus:outline-none focus:ring-2 focus:ring-orange-500"
                >
                  {showPassword ? (
                    <EyeOff className="h-4 w-4" />
                  ) : (
                    <Eye className="h-4 w-4" />
                  )}
                </button>
              </div>
              {fieldErrors.password && (
                <p role="alert" className="mt-1 text-xs text-rose-600">
                  {fieldErrors.password}
                </p>
              )}
            </div>

            {formError && (
              <div
                role="alert"
                className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700"
              >
                {formError}
              </div>
            )}

            <button
              type="submit"
              disabled={submittingLogin}
              className="w-full rounded-xl bg-slate-900 py-2.5 text-sm font-semibold text-white transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {submittingLogin ? "Signing in..." : "Log in"}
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

          {/* Optional, secondary Demo toggle */}
          <div className="mt-5 border-t border-slate-100 pt-4 text-center">
            <button
              type="button"
              onClick={() => setShowDemo((v) => !v)}
              aria-expanded={showDemo}
              className="inline-flex items-center gap-1 text-xs font-medium text-slate-600 hover:text-orange-600"
            >
              <span>Try a demo</span>
              {showDemo ? (
                <ChevronUp className="h-3.5 w-3.5" />
              ) : (
                <ChevronDown className="h-3.5 w-3.5" />
              )}
            </button>

            {showDemo && (
              <form
                onSubmit={handleDemoSubmit}
                noValidate
                className="mt-4 space-y-3 rounded-xl border border-slate-200 bg-slate-50/80 p-4 text-left text-xs"
              >
                <p className="text-slate-600">
                  Try Genie with a temporary demo profile.
                </p>

                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label
                      htmlFor="demo-city"
                      className="mb-1 block font-semibold text-slate-700"
                    >
                      City
                    </label>
                    <select
                      id="demo-city"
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
                    <label
                      htmlFor="demo-diet"
                      className="mb-1 block font-semibold text-slate-700"
                    >
                      Diet
                    </label>
                    <select
                      id="demo-diet"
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
                  <label
                    htmlFor="demo-budget"
                    className="mb-1 block font-semibold text-slate-700"
                  >
                    Budget (₹, optional)
                  </label>
                  <input
                    id="demo-budget"
                    type="text"
                    inputMode="numeric"
                    value={demoBudget}
                    onChange={(e) => {
                      setDemoBudget(e.target.value);
                      if (demoBudgetError) setDemoBudgetError(null);
                    }}
                    aria-invalid={!!demoBudgetError}
                    className={`w-full rounded-lg border bg-white px-2.5 py-2 outline-none focus:border-orange-500 ${
                      demoBudgetError ? "border-rose-400" : "border-slate-200"
                    }`}
                    placeholder="e.g. 500"
                  />
                  {demoBudgetError && (
                    <p role="alert" className="mt-1 text-xs text-rose-600">
                      {demoBudgetError}
                    </p>
                  )}
                </div>

                <div>
                  <span className="mb-1.5 block font-semibold text-slate-700">
                    Allergens
                  </span>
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

                {demoError && (
                  <div
                    role="alert"
                    className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700"
                  >
                    {demoError}
                  </div>
                )}

                <button
                  type="submit"
                  disabled={submittingDemo}
                  className="w-full rounded-xl bg-orange-600 py-2 text-xs font-semibold text-white transition hover:bg-orange-700 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {submittingDemo ? "Starting demo..." : "Continue with demo"}
                </button>
              </form>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
