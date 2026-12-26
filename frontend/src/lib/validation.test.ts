import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import test from "node:test";
import {
  validateEmail,
  validateLoginForm,
  validateLoginPassword,
  validateOptionalWholeBudget,
  validateSignupForm,
  validateSignupPassword,
} from "./validation.ts";

test("validateEmail rejects empty and invalid formats, accepts valid emails", () => {
  assert.equal(validateEmail(""), "Email is required.");
  assert.equal(validateEmail("   "), "Email is required.");
  assert.equal(validateEmail("not-an-email"), "Enter a valid email address.");
  assert.equal(validateEmail("user@domain"), "Enter a valid email address.");
  assert.equal(validateEmail("user@domain.c"), "Enter a valid email address.");
  assert.equal(validateEmail("user name@example.com"), "Enter a valid email address.");
  assert.equal(validateEmail("asha@example.com"), null);
  assert.equal(validateEmail("  asha+test@sub.example.co.in  "), null);
});

test("validateLoginPassword requires non-empty password", () => {
  assert.equal(validateLoginPassword(""), "Password is required.");
  assert.equal(validateLoginPassword("   "), "Password is required.");
  assert.equal(validateLoginPassword("x"), null);
});

test("validateSignupPassword enforces minimum 8 characters", () => {
  assert.equal(validateSignupPassword(""), "Password is required.");
  assert.equal(validateSignupPassword("        "), "Password is required.");
  assert.equal(
    validateSignupPassword("1234567"),
    "Password must be at least 8 characters."
  );
  assert.equal(validateSignupPassword("12345678"), null);
});

test("validateOptionalWholeBudget allows empty and positive whole numbers, rejects invalid", () => {
  assert.deepEqual(validateOptionalWholeBudget(""), { value: null, error: null });
  assert.deepEqual(validateOptionalWholeBudget("   "), { value: null, error: null });
  assert.deepEqual(validateOptionalWholeBudget("500"), { value: 500, error: null });
  assert.deepEqual(validateOptionalWholeBudget(" 1 "), { value: 1, error: null });

  for (const bad of ["0", "-50", "12.5", "12.0", "abc", "500rs", "1e3"]) {
    const res = validateOptionalWholeBudget(bad);
    assert.equal(res.value, null, `expected null value for ${bad}`);
    assert.equal(
      res.error,
      "Budget must be a whole number above 0.",
      `expected error for ${bad}`
    );
  }
});

test("validateLoginForm and validateSignupForm return per-field inline errors", () => {
  const loginErrs = validateLoginForm("bad", "");
  assert.equal(loginErrs.email, "Enter a valid email address.");
  assert.equal(loginErrs.password, "Password is required.");

  const signupRes = validateSignupForm({
    name: " ",
    email: "bad@",
    password: "short",
    defaultBudget: "12.5",
  });
  assert.equal(signupRes.errors.name, "Full name is required.");
  assert.equal(signupRes.errors.email, "Enter a valid email address.");
  assert.equal(signupRes.errors.password, "Password must be at least 8 characters.");
  assert.equal(
    signupRes.errors.defaultBudget,
    "Budget must be a whole number above 0."
  );
  assert.equal(signupRes.parsedBudget, null);
});

test("login page keeps demo secondary without technical jargon and redirects protected pages", () => {
  const loginSrc = fs.readFileSync(
    path.resolve("src/app/login/page.tsx"),
    "utf8"
  );
  assert.ok(loginSrc.includes("Try a demo"));
  assert.ok(loginSrc.includes("Try Genie with a temporary demo profile."));
  assert.ok(loginSrc.includes("Incorrect email or password"));
  assert.ok(!loginSrc.includes("/api/eval/token"));
  assert.ok(!loginSrc.includes("MCP bearer"));

  const homeSrc = fs.readFileSync(path.resolve("src/app/page.tsx"), "utf8");
  const profileSrc = fs.readFileSync(
    path.resolve("src/app/profile/page.tsx"),
    "utf8"
  );
  assert.ok(homeSrc.includes('router.replace("/login")'));
  assert.ok(profileSrc.includes('router.replace("/login")'));
  assert.ok(profileSrc.includes("clearStoredToken()"));
});
