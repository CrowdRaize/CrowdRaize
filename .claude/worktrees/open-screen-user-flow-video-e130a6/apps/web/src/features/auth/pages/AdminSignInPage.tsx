import { Link } from "react-router";
import adminLogo from "@/assets/crowdraise-logo.jpeg";
import { SignInForm } from "../components/SignInForm";

export function AdminSignInPage() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-surface p-gutter-md">
      <section className="flex w-full max-w-[460px] flex-col gap-gutter-lg rounded-lg border border-outline-variant bg-surface-card p-gutter-lg shadow-card sm:p-gutter-xl">
        <div className="flex items-center justify-between">
          <img src={adminLogo} alt="CrowdRaise" className="h-6 w-auto object-contain" />
          <span className="rounded-full bg-secondary-container px-2.5 py-0.5 font-label text-label-sm text-on-secondary-container">Internal admin only</span>
        </div>
        <div>
          <h1 className="font-headline text-headline-md text-on-surface">Admin sign in</h1>
          <p className="mt-1 text-body-md text-on-surface-muted">Enter your admin email and password. You will verify with your authenticator next.</p>
        </div>
        <SignInForm admin />
        <Link to="/login" className="text-center font-label text-label-md text-primary hover:underline">
          Not an admin? Go to the main sign in
        </Link>
      </section>
    </div>
  );
}
