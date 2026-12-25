import { ChevronDown, LogOut, SlidersHorizontal, User } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router";
import { useQueryClient } from "@tanstack/react-query";
import { ROLE_LABEL } from "@/app/nav";
import { signOut } from "@/lib/session";
import type { Me } from "@/stores/auth";

const initials = (name: string) => name.split(/\s+/).filter(Boolean).slice(0, 2).map((p) => p[0]!.toUpperCase()).join("") || "?";

export function UserMenu({ me }: { me: Me }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();
  const qc = useQueryClient();

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    const onDown = (e: MouseEvent) => box.current && !box.current.contains(e.target as Node) && setOpen(false);
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onDown);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onDown);
    };
  }, [open]);

  return (
    <div ref={box} className="relative">
      <button type="button" onClick={() => setOpen((v) => !v)} aria-haspopup="menu" aria-expanded={open} aria-label="Account menu" className="flex items-center gap-gutter-sm rounded p-1 hover:bg-surface-muted">
        <span className="flex h-9 w-9 items-center justify-center rounded-full bg-primary font-label text-label-lg text-on-primary">{initials(me.full_name)}</span>
        <ChevronDown className="hidden h-4 w-4 text-on-surface-muted sm:block" aria-hidden="true" />
      </button>
      {open && (
        <div role="menu" className="absolute right-0 z-40 mt-2 w-64 overflow-hidden rounded-md border border-outline-variant bg-surface-card shadow-[0_12px_32px_rgba(11,40,80,0.12)]">
          <div className="border-b border-outline-variant px-gutter-md py-gutter-sm">
            <p className="truncate font-title text-title-md">{me.full_name}</p>
            <p className="truncate text-body-sm text-on-surface-muted">{me.email}</p>
            <p className="mt-0.5 font-label text-label-sm uppercase text-on-surface-muted">{ROLE_LABEL[me.role]}</p>
          </div>
          <Link role="menuitem" to="/profile" onClick={() => setOpen(false)} className="flex items-center gap-gutter-sm px-gutter-md py-gutter-sm text-body-md hover:bg-surface-muted">
            <User className="h-4 w-4" aria-hidden="true" /> My profile
          </Link>
          <Link role="menuitem" to="/notifications/preferences" onClick={() => setOpen(false)} className="flex items-center gap-gutter-sm px-gutter-md py-gutter-sm text-body-md hover:bg-surface-muted">
            <SlidersHorizontal className="h-4 w-4" aria-hidden="true" /> Notification preferences
          </Link>
          <button
            role="menuitem"
            type="button"
            onClick={async () => {
              setOpen(false);
              await signOut();
              qc.clear();
              navigate("/login", { replace: true });
            }}
            className="flex w-full items-center gap-gutter-sm px-gutter-md py-gutter-sm text-left text-body-md hover:bg-surface-muted"
          >
            <LogOut className="h-4 w-4" aria-hidden="true" /> Sign out
          </button>
        </div>
      )}
    </div>
  );
}
