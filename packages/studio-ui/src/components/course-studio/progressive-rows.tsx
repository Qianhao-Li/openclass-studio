"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";

/** Only mount the next set of controls as the reader approaches it. */
export function ProgressiveRows<T>({ items, children, batch = 12 }: {
  items: T[]; children: (item: T) => ReactNode; batch?: number;
}) {
  const [limit, setLimit] = useState(batch);
  const button = useRef<HTMLButtonElement>(null);
  const more = items.length > limit;
  useEffect(() => {
    const target = button.current;
    if (!target || !more || !window.IntersectionObserver) return;
    const observer = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting) && target.isConnected) {
        observer.disconnect();
        setLimit(count => count + batch);
      }
    }, { root: target.closest("[data-studio-scroll]"), rootMargin: "0px 0px 240px" });
    observer.observe(target);
    return () => observer.disconnect();
  }, [limit, more, batch]);

  return <>
    {items.slice(0, limit).map(children)}
    {more && <button type="button" ref={button} onClick={() => setLimit(count => count + batch)}
      className="w-full rounded-md border border-gray-200 py-2 text-xs font-medium text-gray-700 hover:bg-gray-50">
      Show more
    </button>}
  </>;
}
