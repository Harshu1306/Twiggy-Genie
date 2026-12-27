export const EMAIL_REGEX = /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/;

export function validateEmail(email: string): string | null {
  const trimmed = email.trim();
  if (!trimmed) {
    return "Email is required.";
  }
  if (
    !EMAIL_REGEX.test(trimmed) ||
    trimmed.includes("..") ||
    trimmed.startsWith(".") ||
    trimmed.includes(".@") ||
    trimmed.includes("@.")
  ) {
    return "Enter a valid email address.";
  }
  return null;
}

export interface AuthErrorDisplay {
  message: string;
  action?: "signup" | "signin";
}

export function formatAuthError(
  err: unknown,
  mode: "login" | "signup"
): AuthErrorDisplay {
  if (err && typeof err === "object" && "status" in err) {
    const apiErr = err as {
      status?: number;
      errorCode?: string | null;
      message?: string;
      extra?: Record<string, unknown>;
    };
    const status = apiErr.status ?? 0;

    if (mode === "login") {
      if (status === 401) {
        if (apiErr.extra?.account_exists === false) {
          return {
            message: "We couldn't find an account with this email.",
            action: "signup",
          };
        }
        if (apiErr.extra?.account_exists === true) {
          return {
            message:
              "Incorrect email or password. Please check your password and try again.",
          };
        }
        return {
          message: "Incorrect email or password.",
          action: "signup",
        };
      }
      if (status === 422) {
        return {
          message:
            apiErr.message?.trim() ||
            "Please enter a valid email address and password.",
        };
      }
      if (status >= 500) {
        return {
          message:
            "Our server is temporarily unavailable. Please try signing in again in a moment.",
        };
      }
    } else {
      if (apiErr.errorCode === "EMAIL_EXISTS" || status === 409) {
        return {
          message: "An account with this email already exists.",
          action: "signin",
        };
      }
      if (status === 422) {
        return {
          message:
            apiErr.message?.trim() ||
            "Please check the highlighted fields and try again.",
        };
      }
      if (status >= 500) {
        return {
          message:
            "Our server is temporarily unavailable. Please try creating your account again in a moment.",
        };
      }
    }

    if (apiErr.message && apiErr.message.trim()) {
      return { message: apiErr.message.trim() };
    }
  }

  if (err instanceof TypeError) {
    return {
      message:
        "Unable to connect to the server. Please check your internet connection and try again.",
    };
  }

  if (err instanceof Error && err.message.trim()) {
    if (/failed to fetch|networkerror|load failed/i.test(err.message)) {
      return {
        message:
          "Unable to connect to the server. Please check your internet connection and try again.",
      };
    }
    return { message: err.message.trim() };
  }

  return {
    message:
      mode === "login"
        ? "Unable to sign in right now. Please try again."
        : "Unable to create your account right now. Please try again.",
  };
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
