"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Eye, EyeOff, Loader2 } from "lucide-react";
import { AuthShowcaseLayout } from "@/components/AuthShowcaseLayout";
import { ApiError, setStoredToken, signup } from "@/lib/api";
import { CITIES, KNOWN_ALLERGENS, type DietType } from "@/lib/types";
import {
  type AuthErrorDisplay,
  formatAuthError,
  type SignupFieldErrors,
  validateSignupForm,
} from "@/lib/validation";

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
  const [formError, setFormError] = useState<AuthErrorDisplay | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const prefill = new URLSearchParams(window.location.search).get("email");
    if (prefill && prefill.trim()) {
      setEmail(prefill.trim());
    }
  }, []);

  function toggleAllergen(a: string) {
    setAllergens((prev) =>
      prev.includes(a) ? prev.filter((x) => x !== a) : [...prev, a]
    );
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (submitting) return;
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
      const formatted = formatAuthError(err, "signup");
      if (
        err instanceof ApiError &&
        (err.errorCode === "EMAIL_EXISTS" || err.status === 409)
      ) {
        setFieldErrors((prev) => ({
          ...prev,
          email: "This email is already registered.",
        }));
      }
      setFormError(formatted);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <AuthShowcaseLayout subtitle="Create your profile once. Your diet, allergy, and budget guardrails are enforced automatically on every order.">
      <div>
        <h2 className="font-display text-2xl font-extrabold text-[#2B2321]">
          Create your account
        </h2>
        <p className="mt-1 text-xs text-[#6C5F5A]">
          Set your city, diet, and allergies so Genie only recommends safe dishes.
        </p>
      </div>

      <form onSubmit={handleSubmit} noValidate className="mt-5 space-y-3.5 text-xs">
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <label
              htmlFor="signup-name"
              className="mb-1 block font-semibold text-[#2B2321]"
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
              className={`w-full rounded-2xl border px-3.5 py-2.5 text-sm text-[#2B2321] outline-none transition focus:border-[#2B2321] focus:ring-2 focus:ring-[#F4DC6B] ${
                fieldErrors.name
                  ? "border-[#B43B2E] bg-[#FCECE9]/40"
                  : "border-[#E6DDD0] bg-[#FFFDF8]"
              }`}
              placeholder="Asha Rao"
            />
            {fieldErrors.name && (
              <p role="alert" className="mt-1 text-xs font-medium text-[#B43B2E]">
                {fieldErrors.name}
              </p>
            )}
          </div>

          <div>
            <label
              htmlFor="signup-email"
              className="mb-1 block font-semibold text-[#2B2321]"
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
              className={`w-full rounded-2xl border px-3.5 py-2.5 text-sm text-[#2B2321] outline-none transition focus:border-[#2B2321] focus:ring-2 focus:ring-[#F4DC6B] ${
                fieldErrors.email
                  ? "border-[#B43B2E] bg-[#FCECE9]/40"
                  : "border-[#E6DDD0] bg-[#FFFDF8]"
              }`}
              placeholder="asha@example.com"
            />
            {fieldErrors.email && (
              <p role="alert" className="mt-1 text-xs font-medium text-[#B43B2E]">
                {fieldErrors.email}
              </p>
            )}
          </div>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <label
              htmlFor="signup-password"
              className="mb-1 block font-semibold text-[#2B2321]"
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
                className={`w-full rounded-2xl border py-2.5 pl-3.5 pr-10 text-sm text-[#2B2321] outline-none transition focus:border-[#2B2321] focus:ring-2 focus:ring-[#F4DC6B] ${
                  fieldErrors.password
                    ? "border-[#B43B2E] bg-[#FCECE9]/40"
                    : "border-[#E6DDD0] bg-[#FFFDF8]"
                }`}
                placeholder="At least 8 characters"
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

          <div>
            <label
              htmlFor="signup-city"
              className="mb-1 block font-semibold text-[#2B2321]"
            >
              City
            </label>
            <select
              id="signup-city"
              value={city}
              onChange={(e) => setCity(e.target.value)}
              className="w-full rounded-2xl border border-[#E6DDD0] bg-[#FFFDF8] px-3.5 py-2.5 text-sm text-[#2B2321] outline-none transition focus:border-[#2B2321] focus:ring-2 focus:ring-[#F4DC6B]"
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
            className="mb-1 block font-semibold text-[#2B2321]"
          >
            Delivery Address (optional)
          </label>
          <input
            id="signup-address"
            type="text"
            value={address}
            onChange={(e) => setAddress(e.target.value)}
            className="w-full rounded-2xl border border-[#E6DDD0] bg-[#FFFDF8] px-3.5 py-2.5 text-sm text-[#2B2321] outline-none transition focus:border-[#2B2321] focus:ring-2 focus:ring-[#F4DC6B]"
            placeholder="100 Feet Road, Indiranagar"
          />
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <label
              htmlFor="signup-diet"
              className="mb-1 block font-semibold text-[#2B2321]"
            >
              Diet
            </label>
            <select
              id="signup-diet"
              value={diet}
              onChange={(e) => setDiet(e.target.value as DietType)}
              className="w-full rounded-2xl border border-[#E6DDD0] bg-[#FFFDF8] px-3.5 py-2.5 text-sm text-[#2B2321] outline-none transition focus:border-[#2B2321] focus:ring-2 focus:ring-[#F4DC6B]"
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
              className="mb-1 block font-semibold text-[#2B2321]"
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
              className={`w-full rounded-2xl border px-3.5 py-2.5 text-sm text-[#2B2321] outline-none transition focus:border-[#2B2321] focus:ring-2 focus:ring-[#F4DC6B] ${
                fieldErrors.defaultBudget
                  ? "border-[#B43B2E] bg-[#FCECE9]/40"
                  : "border-[#E6DDD0] bg-[#FFFDF8]"
              }`}
              placeholder="e.g. 500"
            />
            {fieldErrors.defaultBudget && (
              <p role="alert" className="mt-1 text-xs font-medium text-[#B43B2E]">
                {fieldErrors.defaultBudget}
              </p>
            )}
          </div>
        </div>

        <div>
          <span className="mb-1.5 block font-semibold text-[#2B2321]">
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
                  className={`rounded-full border px-3 py-1 text-[11px] font-semibold transition ${
                    active
                      ? "border-[#2B2321] bg-[#2B2321] text-[#FAF6EE]"
                      : "border-[#E6DDD0] bg-[#FAF6EE] text-[#2B2321] hover:border-[#2B2321]/50"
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
            className="rounded-2xl border border-[#B43B2E]/30 bg-[#FCECE9] px-3.5 py-2.5 text-xs font-medium text-[#B43B2E]"
          >
            <span>{formError.message}</span>
            {formError.action === "signin" && (
              <>
                {" "}
                <Link
                  href={
                    email.trim()
                      ? `/login?email=${encodeURIComponent(email.trim())}`
                      : "/login"
                  }
                  className="font-bold text-[#2B2321] underline decoration-[#B43B2E] decoration-2 underline-offset-2 hover:text-[#B43B2E]"
                >
                  Please sign in
                </Link>
              </>
            )}
          </div>
        )}

        <button
          type="submit"
          disabled={submitting}
          aria-busy={submitting}
          className="btn-lift flex w-full items-center justify-center gap-2 rounded-full bg-[#2B2321] py-3 text-sm font-bold text-[#FAF6EE] hover:bg-[#3F3431] disabled:cursor-not-allowed disabled:opacity-50"
        >
          {submitting && <Loader2 className="h-4 w-4 animate-spin" />}
          {submitting ? "Creating account..." : "Sign up"}
        </button>
      </form>

      <p className="mt-4 text-center text-xs text-[#6C5F5A]">
        Already have an account?{" "}
        <Link
          href="/login"
          className="font-bold text-[#2B2321] underline decoration-[#F4DC6B] decoration-2 underline-offset-4 hover:decoration-[#2B2321]"
        >
          Log in
        </Link>
      </p>
    </AuthShowcaseLayout>
  );
}
