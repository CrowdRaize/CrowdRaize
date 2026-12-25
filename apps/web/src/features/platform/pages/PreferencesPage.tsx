import { Loader2, Lock } from "lucide-react";
import { useMemo, useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { ApiError } from "@/lib/api";
import { HubHeader } from "../components/HubHeader";
import { usePreferences, useSavePreferences } from "../hooks";
import type { PreferenceRow } from "../types";

type Channel = "in_app" | "email" | "push";
const CHANNELS: { key: Channel; label: string }[] = [
  { key: "in_app", label: "In-app" },
  { key: "email", label: "Email" },
  { key: "push", label: "Push" },
];

export function PreferencesPage() {
  const prefs = usePreferences();
  const save = useSavePreferences();
  // Edits are kept as overrides on top of what the server returned, keyed by event type.
  const [edits, setEdits] = useState<Record<string, Partial<Record<Channel, boolean>>>>({});
  const [saved, setSaved] = useState(false);

  const rows = prefs.data;
  const groups = useMemo(() => {
    const map = new Map<string, { title: string; rows: PreferenceRow[] }>();
    for (const r of rows ?? []) {
      const g = map.get(r.category) ?? { title: r.category_title, rows: [] };
      g.rows.push(r);
      map.set(r.category, g);
    }
    return [...map.values()];
  }, [rows]);

  const value = (r: PreferenceRow, c: Channel) => edits[r.event_type]?.[c] ?? r[c];
  const dirty = Object.keys(edits).length > 0;

  const toggle = (r: PreferenceRow, c: Channel) => {
    setSaved(false);
    setEdits((prev) => {
      const next = { ...prev, [r.event_type]: { ...prev[r.event_type], [c]: !value(r, c) } };
      // Drop the override when it matches the server again, so "Save" only enables for real changes.
      const row = next[r.event_type]!;
      for (const ch of CHANNELS) if (row[ch.key] === r[ch.key]) delete row[ch.key];
      if (Object.keys(row).length === 0) delete next[r.event_type];
      return next;
    });
  };

  const submit = () => {
    const changed = (rows ?? []).filter((r) => edits[r.event_type]).map((r) => ({ event_type: r.event_type, in_app: value(r, "in_app"), email: value(r, "email"), push: value(r, "push") }));
    save.mutate(changed, {
      onSuccess: () => {
        setEdits({});
        setSaved(true);
      },
    });
  };

  const error = save.error instanceof ApiError ? (save.error.code === "preference_locked" ? "Mandatory notifications cannot be turned off." : save.error.message) : save.error ? "Could not save your preferences. Try again." : null;

  return (
    <div className="mx-auto flex w-full max-w-[880px] flex-col gap-gutter-lg">
      <HubHeader />
      {prefs.isPending ? (
        <p role="status" className="flex items-center gap-gutter-sm text-body-md text-on-surface-muted">
          <Loader2 className="h-5 w-5 animate-spin" aria-hidden="true" /> Loading preferences...
        </p>
      ) : prefs.isError ? (
        <Alert title="Preferences did not load">
          <button type="button" onClick={() => prefs.refetch()} className="font-label text-label-lg underline">
            Try again
          </button>
        </Alert>
      ) : (
        <>
          <section className="flex flex-col gap-gutter-md rounded-md border border-outline-variant bg-surface-card p-gutter-lg shadow-card">
            <div>
              <h2 className="font-headline text-headline-sm text-on-surface">Delivery channels</h2>
              <p className="text-body-sm text-on-surface-muted">Choose how you hear about each event. Notifications marked required are always delivered.</p>
            </div>
            {groups.map((g) => (
              <fieldset key={g.title} className="flex flex-col gap-gutter-sm">
                <legend className="mb-1 font-label text-label-md uppercase text-on-surface-muted">{g.title}</legend>
                {g.rows.map((r) => (
                  <div key={r.event_type} className="flex flex-wrap items-center justify-between gap-gutter-md rounded border border-outline-variant bg-surface p-gutter-md">
                    <span className="min-w-0">
                      <strong className="block font-title text-title-md">{r.title}</strong>
                      {r.mandatory && (
                        <span className="inline-flex items-center gap-1 text-body-sm text-on-surface-muted">
                          <Lock className="h-3 w-3" aria-hidden="true" /> Required: always delivered
                        </span>
                      )}
                    </span>
                    <span className="flex gap-gutter-md">
                      {CHANNELS.filter((c) => r.channels.includes(c.key)).map((c) => (
                        <label key={c.key} className="flex items-center gap-1.5 text-body-sm">
                          <input
                            type="checkbox"
                            className="h-4 w-4 rounded border-outline text-primary"
                            checked={r.mandatory ? true : value(r, c.key)}
                            disabled={r.mandatory}
                            onChange={() => toggle(r, c.key)}
                            aria-label={`${r.title}: ${c.label}`}
                          />
                          {c.label}
                        </label>
                      ))}
                    </span>
                  </div>
                ))}
              </fieldset>
            ))}
          </section>
          {error && <Alert>{error}</Alert>}
          {saved && <Alert tone="success">Preferences saved.</Alert>}
          <div className="flex justify-end">
            <Button className="w-full sm:w-auto" disabled={!dirty} loading={save.isPending} loadingLabel="Saving..." onClick={submit}>
              Save preferences
            </Button>
          </div>
        </>
      )}
    </div>
  );
}
