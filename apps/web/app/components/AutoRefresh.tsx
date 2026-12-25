"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";

/** Reloads the page's data every few seconds, so a run in progress can be watched. */
export function AutoRefresh({ seconds = 10 }: { seconds?: number }) {
  const router = useRouter();
  const [on, setOn] = useState(false);

  useEffect(() => {
    if (!on) return;
    const timer = setInterval(() => router.refresh(), seconds * 1000);
    return () => clearInterval(timer);
  }, [on, seconds, router]);

  return (
    <label className="check live">
      <input type="checkbox" checked={on} onChange={(e) => setOn(e.target.checked)} />
      Live: refresh every {seconds}s
    </label>
  );
}
