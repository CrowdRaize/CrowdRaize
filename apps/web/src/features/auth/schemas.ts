import { z } from "zod";

// Mirrors the backend policy (auth/passwords.py): 12 to 128 characters. The server also rejects common passwords.
export const PASSWORD_MIN = 12;
export const PASSWORD_MAX = 128;

const email = z.string().trim().min(1, "Enter your email address.").email("Enter a valid email address.").max(254);
const newPassword = z
  .string()
  .min(PASSWORD_MIN, `Use ${PASSWORD_MIN} to ${PASSWORD_MAX} characters.`)
  .max(PASSWORD_MAX, `Use ${PASSWORD_MIN} to ${PASSWORD_MAX} characters.`);

export const loginSchema = z.object({
  email,
  password: z.string().min(1, "Enter your password.").max(PASSWORD_MAX),
});
export type LoginValues = z.infer<typeof loginSchema>;

export const registerSchema = z
  .object({
    full_name: z.string().trim().min(2, "Enter your full legal name.").max(120),
    email,
    password: newPassword,
    confirm: z.string(),
    // A refinement (not z.literal) so a missing tick does not stop the password-match check below from running.
    terms: z.boolean().refine((v) => v, "You must accept the Terms of Service to create an account."),
  })
  .refine((v) => v.password === v.confirm, { path: ["confirm"], message: "Passwords do not match. Re-enter both fields to continue." });
export type RegisterValues = z.infer<typeof registerSchema>;

export const emailOnlySchema = z.object({ email });
export type EmailOnlyValues = z.infer<typeof emailOnlySchema>;

export const resetSchema = z
  .object({ new_password: newPassword, confirm: z.string() })
  .refine((v) => v.new_password === v.confirm, { path: ["confirm"], message: "Passwords do not match. Re-enter both fields to continue." });
export type ResetValues = z.infer<typeof resetSchema>;

export const mfaSchema = z.object({ code: z.string().trim().min(6, "Enter the 6-digit code from your authenticator app.").max(20) });
export type MfaValues = z.infer<typeof mfaSchema>;
