"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { ChevronDown, ChevronUp, Eye, EyeOff, Loader2 } from "lucide-react";
import { AuthShowcaseLayout } from "@/components/AuthShowcaseLayout";
import { createDemoEvalToken, login, setStoredToken } from "@/lib/api";
import { CITIES, KNOWN_ALLERGENS, type DietType } from "@/lib/types";
import {
  type AuthErrorDisplay,
  formatAuthError,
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
  const [formError, setFormError] = useState<AuthErrorDisplay | null>(null);
  const [submittingLogin, setSubmittingLogin] = useState(false);

  const [showDemo, setShowDemo] = useState(false);
  const [demoCity, setDemoCity] = useState<string>("Bengaluru");
  const [demoDiet, setDemoDiet] = useState<DietType>("veg");
  const [demoAllergens, setDemoAllergens] = useState<string[]>(["peanut"]);
  const [demoBudget, setDemoBudget] = useState("");
  const [demoBudgetError, setDemoBudgetError] = useState<string | null>(null);
  const [demoError, setDemoError] = useState<string | null>(null);
  const [submittingDemo, setSubmittingDemo] = useState(false);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const prefill = new URLSearchParams(window.location.search).get("email");
    if (prefill && prefill.trim()) {
      setEmail(prefill.trim());
    }
  }, []);

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault();
    if (submittingLogin) return;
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
      const formatted = formatAuthError(err, "login");
      setFormError(
        formatted.message
          ? formatted
          : { message: "Incorrect email or password" }
      );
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
      setDemoError(formatAuthError(err, "login").message);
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
    <AuthShowcaseLayout subtitle="Tell Genie what you're in the mood for. Every search and cart action checks your diet, allergies, and budget.">
      <div>
        <h2 className="font-display text-2xl font-extrabold text-[#2B2321]">
          Welcome back
        </h2>
        <p className="mt-1 text-xs text-[#6C5F5A]">
          Sign in to your Twiggy Genie account.
        </p>
      </div>

      <form onSubmit={handleLogin} noValidate className="mt-6 space-y-4">
        <div>
          <label
            htmlFor="login-email"
            className="mb-1 block text-xs font-semibold text-[#2B2321]"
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
            className={`w-full rounded-2xl border px-3.5 py-2.5 text-sm text-[#2B2321] outline-none transition focus:border-[#2B2321] focus:ring-2 focus:ring-[#F4DC6B] ${
              fieldErrors.email
                ? "border-[#B43B2E] bg-[#FCECE9]/40"
                : "border-[#E6DDD0] bg-[#FFFDF8]"
            }`}
            placeholder="you@example.com"
          />
          {fieldErrors.email && (
            <p role="alert" className="mt-1 text-xs font-medium text-[#B43B2E]">
              {fieldErrors.email}
            </p>
          )}
        </div>

        <div>
          <label
            htmlFor="login-password"
            className="mb-1 block text-xs font-semibold text-[#2B2321]"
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
              className={`w-full rounded-2xl border py-2.5 pl-3.5 pr-10 text-sm text-[#2B2321] outline-none transition focus:border-[#2B2321] focus:ring-2 focus:ring-[#F4DC6B] ${
                fieldErrors.password
                  ? "border-[#B43B2E] bg-[#FCECE9]/40"
                  : "border-[#E6DDD0] bg-[#FFFDF8]"
              }`}
              placeholder="Enter your password"
            />
            <button
              type="button"
              onClick={() => setShowPassword((v) => !v)}
              aria-label={showPassword ? "Hide password" : "Show password"}
              aria-pressed={showPassword}
              className="absolute right-2 top-1/2 -translate-y-1/2 rounded-xl p-1.5 text-[#6C5F5A] hover:bg-[#FAF6EE] hover:text-[#2B2321] focus:outline-none focus:ring-2 focus:ring-[#2B2321]"
            >
              {showPassword ? (
                <EyeOff className="h-4 w-4" />
              ) : (
                <Eye className="h-4 w-4" />
              )}
            </button>
          </div>
          {fieldErrors.password && (
            <p role="alert" className="mt-1 text-xs font-medium text-[#B43B2E]">
              {fieldErrors.password}
            </p>
          )}
        </div>

        {formError && (
          <div
            role="alert"
            className="rounded-2xl border border-[#B43B2E]/30 bg-[#FCECE9] px-3.5 py-2.5 text-xs font-medium text-[#B43B2E]"
          >
            <span>{formError.message}</span>
            {formError.action === "signup" && (
              <>
                {" "}
                <Link
                  href={
                    email.trim()
                      ? `/signup?email=${encodeURIComponent(email.trim())}`
                      : "/signup"
                  }
                  className="font-bold text-[#2B2321] underline decoration-[#B43B2E] decoration-2 underline-offset-2 hover:text-[#B43B2E]"
                >
                  Please sign up
                </Link>
              </>
            )}
          </div>
        )}

        <button
          type="submit"
          disabled={submittingLogin}
          aria-busy={submittingLogin}
          className="btn-lift flex w-full items-center justify-center gap-2 rounded-full bg-[#2B2321] py-3 text-sm font-bold text-[#FAF6EE] hover:bg-[#3F3431] disabled:cursor-not-allowed disabled:opacity-50"
        >
          {submittingLogin && <Loader2 className="h-4 w-4 animate-spin" />}
          {submittingLogin ? "Signing in..." : "Log in"}
        </button>
      </form>

      <p className="mt-4 text-center text-xs text-[#6C5F5A]">
        New to Twiggy?{" "}
        <Link
          href="/signup"
          className="font-bold text-[#2B2321] underline decoration-[#F4DC6B] decoration-2 underline-offset-4 hover:decoration-[#2B2321]"
        >
          Create an account
        </Link>
      </p>

      {/* Optional, secondary Demo toggle */}
      <div className="mt-5 border-t border-[#E6DDD0] pt-4 text-center">
        <button
          type="button"
          onClick={() => setShowDemo((v) => !v)}
          aria-expanded={showDemo}
          className="inline-flex items-center gap-1 rounded-full px-3 py-1 text-xs font-semibold text-[#6C5F5A] transition hover:bg-[#FAF6EE] hover:text-[#2B2321]"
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
            className="mt-3 space-y-3 rounded-2xl border border-[#E6DDD0] bg-[#FAF6EE] p-4 text-left text-xs"
          >
            <p className="text-[#6C5F5A]">
              Try Genie with a temporary demo profile.
            </p>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label
                  htmlFor="demo-city"
                  className="mb-1 block font-semibold text-[#2B2321]"
                >
                  City
                </label>
                <select
                  id="demo-city"
                  value={demoCity}
                  onChange={(e) => setDemoCity(e.target.value)}
                  className="w-full rounded-xl border border-[#E6DDD0] bg-white px-2.5 py-2 text-[#2B2321]"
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
                  className="mb-1 block font-semibold text-[#2B2321]"
                >
                  Diet
                </label>
                <select
                  id="demo-diet"
                  value={demoDiet}
                  onChange={(e) => setDemoDiet(e.target.value as DietType)}
                  className="w-full rounded-xl border border-[#E6DDD0] bg-white px-2.5 py-2 text-[#2B2321]"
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
                className="mb-1 block font-semibold text-[#2B2321]"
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
                className={`w-full rounded-xl border bg-white px-2.5 py-2 text-[#2B2321] outline-none focus:border-[#2B2321] ${
                  demoBudgetError ? "border-[#B43B2E]" : "border-[#E6DDD0]"
                }`}
                placeholder="e.g. 500"
              />
              {demoBudgetError && (
                <p role="alert" className="mt-1 text-xs font-medium text-[#B43B2E]">
                  {demoBudgetError}
                </p>
              )}
            </div>

            <div>
              <span className="mb-1.5 block font-semibold text-[#2B2321]">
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
                      className={`rounded-full border px-2.5 py-1 text-[11px] font-semibold transition ${
                        active
                          ? "border-[#2B2321] bg-[#2B2321] text-[#FAF6EE]"
                          : "border-[#E6DDD0] bg-white text-[#2B2321]"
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
                className="rounded-xl border border-[#B43B2E]/30 bg-[#FCECE9] px-3 py-2 text-xs text-[#B43B2E]"
              >
                {demoError}
              </div>
            )}

            <button
              type="submit"
              disabled={submittingDemo}
              aria-busy={submittingDemo}
              className="btn-lift flex w-full items-center justify-center gap-2 rounded-full bg-[#F4DC6B] py-2.5 text-xs font-bold text-[#2B2321] hover:bg-[#EBD052] disabled:cursor-not-allowed disabled:opacity-50"
            >
              {submittingDemo && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              {submittingDemo ? "Starting demo..." : "Continue with demo"}
            </button>
          </form>
        )}
      </div>
    </AuthShowcaseLayout>
  );
}
