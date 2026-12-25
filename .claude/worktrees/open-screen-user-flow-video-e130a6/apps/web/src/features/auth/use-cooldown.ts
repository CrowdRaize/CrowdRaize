import { useCallback, useEffect, useState } from "react";

/** Counts down from `start()` seconds. Used for the resend-email cooldown. */
export function useCooldown() {
  const [left, setLeft] = useState(0);
  useEffect(() => {
    if (left <= 0) return;
    const t = setTimeout(() => setLeft((n) => n - 1), 1000);
    return () => clearTimeout(t);
  }, [left]);
  const start = useCallback((s = 60) => setLeft(s), []);
  return { left, start };
}
