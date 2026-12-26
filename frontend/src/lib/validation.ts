export const EMAIL_REGEX = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

export function validateEmail(email: string): string | null {
  const trimmed = email.trim();
  if (!trimmed) {
    return "Email is required.";
  }
  if (!EMAIL_REGEX.test(trimmed)) {
    return "Enter a valid email address.";
  }
  return null;
}

export function validateLoginPassword(password: string): string | null {
  if (!password.trim()) {
    return "Password is required.";
  }
  return null;
}

export function validateSignupPassword(password: string): string | null {
  if (!password.trim()) {
    return "Password is required.";
  }
  if (password.length < 8) {
    return "Password must be at least 8 characters.";
  }
  return null;
}

export function validateName(name: string): string | null {
  if (!name.trim()) {
    return "Full name is required.";
  }
  return null;
}

export function validateOptionalWholeBudget(raw: string): {
  value: number | null;
  error: string | null;
} {
  const trimmed = raw.trim();
  if (!trimmed) {
    return { value: null, error: null };
  }
  if (!/^\d+$/.test(trimmed)) {
    return { value: null, error: "Budget must be a whole number above 0." };
  }
  const parsed = Number.parseInt(trimmed, 10);
  if (!Number.isSafeInteger(parsed) || parsed <= 0) {
    return { value: null, error: "Budget must be a whole number above 0." };
  }
  return { value: parsed, error: null };
}

export interface LoginFieldErrors {
  email?: string;
  password?: string;
}

export function validateLoginForm(
  email: string,
  password: string
): LoginFieldErrors {
  const errors: LoginFieldErrors = {};
  const emailErr = validateEmail(email);
  if (emailErr) errors.email = emailErr;
  const passErr = validateLoginPassword(password);
  if (passErr) errors.password = passErr;
  return errors;
}

export interface SignupFieldErrors {
  name?: string;
  email?: string;
  password?: string;
  defaultBudget?: string;
}

export function validateSignupForm(fields: {
  name: string;
  email: string;
  password: string;
  defaultBudget: string;
}): { errors: SignupFieldErrors; parsedBudget: number | null } {
  const errors: SignupFieldErrors = {};
  const nameErr = validateName(fields.name);
  if (nameErr) errors.name = nameErr;

  const emailErr = validateEmail(fields.email);
  if (emailErr) errors.email = emailErr;

  const passErr = validateSignupPassword(fields.password);
  if (passErr) errors.password = passErr;

  const budgetRes = validateOptionalWholeBudget(fields.defaultBudget);
  if (budgetRes.error) errors.defaultBudget = budgetRes.error;

  return { errors, parsedBudget: budgetRes.value };
}
