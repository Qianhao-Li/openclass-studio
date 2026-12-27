/** Observe the board's scroll viewport after the node view has been attached. */
export function loadNearbyFigure(element: HTMLElement, signal: AbortSignal, load: () => void) {
  let observer: IntersectionObserver | undefined;
  signal.addEventListener("abort", () => observer?.disconnect(), { once: true });
  queueMicrotask(() => {
    if (signal.aborted) return;
    observer = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) {
        observer?.disconnect();
        load();
      }
    }, {
      // A viewport root is clipped by the nested board scroller before its margin
      // applies. Using the scroller itself gives the next figures time to render.
      root: element.closest("[data-board-scroll-container]"),
      rootMargin: "1200px 0px",
    });
    observer.observe(element);
  });
}
