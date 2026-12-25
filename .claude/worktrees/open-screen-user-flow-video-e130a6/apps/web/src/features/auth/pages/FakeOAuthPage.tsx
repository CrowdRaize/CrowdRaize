import { useQuery } from "@tanstack/react-query";
import { type FormEvent, type ReactNode, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { Alert } from "@/components/ui/Alert";
import { AuthCard, AuthShell } from "@/components/ui/AuthShell";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/TextField";
import { getPublicConfig } from "../api";
import { PROVIDER_LABEL, isSocialProvider } from "../social";

/**
 * Stand-in for the provider's own sign-in page, used only while the backend runs that provider in fake mode (local
 * development, demos). It builds the `fake:<subject>:<email>:1:<name>` code the fake adapter understands, then returns
 * to the same callback the real provider would use. In real mode the page refuses to render.
 */
export function FakeOAuthPage() {
  const { provider: raw } = useParams();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const provider = isSocialProvider(raw) ? raw : null;
  const { data: config, isPending } = useQuery({ queryKey: ["public-config"], queryFn: getPublicConfig, staleTime: 5 * 60 * 1000 });
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const state = params.get("state") ?? "";

  if (!provider) return <Refusal>This sign-in provider is not supported.</Refusal>;
  if (isPending) return null;
  if (config?.provider_modes?.[`oauth_${provider}`] !== "fake") return <Refusal>This page exists only while {PROVIDER_LABEL[provider]} runs in test mode.</Refusal>;

  const back = (query: Record<string, string>) => navigate(`/auth/callback/${provider}?${new URLSearchParams({ ...query, state }).toString()}`, { replace: true });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const clean = email.trim().toLowerCase();
    if (!clean.includes("@")) return;
    back({ code: `fake:${provider}-${clean.replace(/[^a-z0-9]/g, "")}:${clean}:1:${name.trim() || "Test User"}` });
  };

  return (
    <AuthShell headline="Test sign-in" intro={`A stand-in for the ${PROVIDER_LABEL[provider]} sign-in page. Nothing here leaves your computer.`}>
      <AuthCard title={`Sign in with ${PROVIDER_LABEL[provider]} (test)`} description="Pretend to be this person.">
        <form onSubmit={submit} noValidate className="flex flex-col gap-gutter-md">
          <TextField label="Email" type="email" autoComplete="off" value={email} onChange={(e) => setEmail(e.target.value)} />
          <TextField label="Name" autoComplete="off" value={name} onChange={(e) => setName(e.target.value)} />
          <Button type="submit">Continue</Button>
          <Button variant="secondary" onClick={() => back({ code: "fake:error" })}>
            Simulate a provider error
          </Button>
          <Button variant="ghost" onClick={() => back({ error: "access_denied" })}>
            Cancel
          </Button>
        </form>
      </AuthCard>
    </AuthShell>
  );
}

function Refusal({ children }: { children: ReactNode }) {
  return (
    <AuthShell headline="Test sign-in" intro="This page is for local development only.">
      <AuthCard title="Not available">
        <Alert tone="warning">{children}</Alert>
        <Link to="/login" className="font-label text-label-lg text-primary hover:underline">
          Back to sign in
        </Link>
      </AuthCard>
    </AuthShell>
  );
}
