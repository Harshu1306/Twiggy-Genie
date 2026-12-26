"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Eye, EyeOff, Sparkles } from "lucide-react";
import { ApiError, setStoredToken, signup } from "@/lib/api";
import { CITIES, KNOWN_ALLERGENS, type DietType } from "@/lib/types";
import { type SignupFieldErrors, validateSignupForm } from "@/lib/validation";

export default function SignupPage() {
  const router = useRouter();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [city, setCity] = useState<string>("Bengaluru");
  const [address, setAddress] = useState("");
  const [diet, setDiet] = useState<DietType>("veg");
  const [allergens, setAllergens] = useState<string[]>([]);
  const [defaultBudget, setDefaultBudget] = useState("");
  const [fieldErrors, setFieldErrors] = useState<SignupFieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  function toggleAllergen(a: string) {
    setAllergens((prev) =>
      prev.includes(a) ? prev.filter((x) => x !== a) : [...prev, a]
    );
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setFormError(null);

    const { errors, parsedBudget } = validateSignupForm({
      name,
      email,
      password,
      defaultBudget,
    });
    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) {
      return;
    }

    setSubmitting(true);
    try {
      const res = await signup({
        name: name.trim(),
        email: email.trim(),
        password,
        city,
        address: address.trim() || undefined,
        diet,
        allergens,
        default_budget: parsedBudget,
      });
      setStoredToken(res.token);
      router.push("/");
    } catch (err) {
      if (
        err instanceof ApiError &&
        (err.errorCode === "EMAIL_EXISTS" || err.status === 409)
      ) {
        setFieldErrors((prev) => ({
          ...prev,
          email:
            "An account with this email already exists. Try logging in instead.",
        }));
      } else {
        setFormError(
          err instanceof Error ? err.message : "Unable to create account."
        );
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50 px-4 py-10">
      <div className="w-full max-w-lg rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-orange-600 text-white">
            <Sparkles className="h-4 w-4" />
          </div>
          <div>
            <h1 className="text-lg font-bold text-slate-900">
              Create Twiggy Account
            </h1>
            <p className="text-xs text-slate-500">
              Your diet, allergens, and budget are enforced automatically
            </p>
          </div>
        </div>

        <form onSubmit={handleSubmit} noValidate className="mt-5 space-y-3.5 text-xs">
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label
                htmlFor="signup-name"
                className="mb-1 block font-semibold text-slate-700"
              >
                Full Name
              </label>
              <input
                id="signup-name"
                type="text"
                autoComplete="name"
                value={name}
                onChange={(e) => {
                  setName(e.target.value);
                  if (fieldErrors.name) {
                    setFieldErrors((prev) => ({ ...prev, name: undefined }));
                  }
                }}
                aria-invalid={!!fieldErrors.name}
                className={`w-full rounded-xl border px-3 py-2 text-sm outline-none focus:border-orange-500 ${
                  fieldErrors.name ? "border-rose-400 bg-rose-50/30" : "border-slate-200"
                }`}
                placeholder="Asha Rao"
              />
              {fieldErrors.name && (
                <p role="alert" className="mt-1 text-xs text-rose-600">
                  {fieldErrors.name}
                </p>
              )}
            </div>

            <div>
              <label
                htmlFor="signup-email"
                className="mb-1 block font-semibold text-slate-700"
              >
                Email
              </label>
              <input
                id="signup-email"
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
                placeholder="asha@example.com"
              />
              {fieldErrors.email && (
                <p role="alert" className="mt-1 text-xs text-rose-600">
                  {fieldErrors.email}
                </p>
              )}
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label
                htmlFor="signup-password"
                className="mb-1 block font-semibold text-slate-700"
              >
                Password (min 8 characters)
              </label>
              <div className="relative">
                <input
                  id="signup-password"
                  type={showPassword ? "text" : "password"}
                  autoComplete="new-password"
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
                  placeholder="At least 8 characters"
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

            <div>
              <label
                htmlFor="signup-city"
                className="mb-1 block font-semibold text-slate-700"
              >
                City
              </label>
              <select
                id="signup-city"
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
          </div>

          <div>
            <label
              htmlFor="signup-address"
              className="mb-1 block font-semibold text-slate-700"
            >
              Delivery Address (optional)
            </label>
            <input
              id="signup-address"
              type="text"
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm outline-none focus:border-orange-500"
              placeholder="100 Feet Road, Indiranagar"
            />
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <div>
              <label
                htmlFor="signup-diet"
                className="mb-1 block font-semibold text-slate-700"
              >
                Diet
              </label>
              <select
                id="signup-diet"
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
              <label
                htmlFor="signup-budget"
                className="mb-1 block font-semibold text-slate-700"
              >
                Default Budget (₹, optional)
              </label>
              <input
                id="signup-budget"
                type="text"
                inputMode="numeric"
                value={defaultBudget}
                onChange={(e) => {
                  setDefaultBudget(e.target.value);
                  if (fieldErrors.defaultBudget) {
                    setFieldErrors((prev) => ({
                      ...prev,
                      defaultBudget: undefined,
                    }));
                  }
                }}
                aria-invalid={!!fieldErrors.defaultBudget}
                className={`w-full rounded-xl border px-3 py-2 text-sm outline-none focus:border-orange-500 ${
                  fieldErrors.defaultBudget ? "border-rose-400 bg-rose-50/30" : "border-slate-200"
                }`}
                placeholder="e.g. 500"
              />
              {fieldErrors.defaultBudget && (
                <p role="alert" className="mt-1 text-xs text-rose-600">
                  {fieldErrors.defaultBudget}
                </p>
              )}
            </div>
          </div>

          <div>
            <span className="mb-1.5 block font-semibold text-slate-700">
              Allergens
            </span>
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

          {formError && (
            <div
              role="alert"
              className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700"
            >
              {formError}
            </div>
          )}

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-xl bg-orange-600 py-2.5 text-sm font-semibold text-white transition hover:bg-orange-700 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {submitting ? "Creating account..." : "Sign up"}
          </button>
        </form>

        <p className="mt-4 text-center text-xs text-slate-500">
          Already have an account?{" "}
          <Link
            href="/login"
            className="font-semibold text-orange-600 hover:underline"
          >
            Log in
          </Link>
        </p>
      </div>
    </div>
  );
}
