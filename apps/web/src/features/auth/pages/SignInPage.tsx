import { FileSignature, Flag, Handshake, Rocket } from "lucide-react";
import { Link } from "react-router";
import { AuthCard, AuthShell } from "@/components/ui/AuthShell";
import { SignInForm } from "../components/SignInForm";

export function SignInPage() {
  return (
    <AuthShell
      intro="Connecting verified founders, accredited investors, and automation engineers in one regulated workspace."
      points={[
        { icon: Rocket, title: "From pitch creation to raising funds", text: "Build your pitch with AI support and take it all the way to a funded round." },
        { icon: Handshake, title: "Collaborate with potential investors", text: "Share your pitch, answer questions and negotiate directly with interested investors." },
        { icon: FileSignature, title: "Automated contracts after real-time negotiation", text: "Contracts are generated from the agreed terms and signed with e-signatures." },
        { icon: Flag, title: "Milestone releases", text: "Funds are held as a Held Payment and released as each milestone is met." },
      ]}
      footnote="US eligibility and accredited-investor verification apply."
    >
      <AuthCard
        title="Sign in to CrowdRaise"
        description="Access your Founder, Investor, or Engineer workspace."
        footer={
          <>
            <span className="text-on-surface-muted">New to CrowdRaise?</span>
            <Link to="/register" className="font-label text-label-lg text-primary hover:underline">
              Create account
            </Link>
          </>
        }
      >
        <SignInForm />
      </AuthCard>
      <p className="text-center text-body-sm text-on-surface-muted">Admin accounts are provisioned internally and are not created here.</p>
    </AuthShell>
  );
}
