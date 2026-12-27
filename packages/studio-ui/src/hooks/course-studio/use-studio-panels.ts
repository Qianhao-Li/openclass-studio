import { useCallback, useState, useSyncExternalStore } from "react";
// Keep phones in reading mode when rotated without changing short desktop windows.
const MOBILE_LAYOUT = "(max-width: 700px), (pointer: coarse) and (max-width: 1024px) and (max-height: 500px)";

function subscribeViewport(listener: () => void) {
  const query = window.matchMedia(MOBILE_LAYOUT);
  query.addEventListener("change", listener);
  return () => query.removeEventListener("change", listener);
}

export function useStudioPanels(lessonId: string | undefined) {
  const mobile = useSyncExternalStore(subscribeViewport, () => window.matchMedia(MOBILE_LAYOUT).matches, () => true);
  // Start with both reading areas visible and keep the toolbar out of the way on phones.
  const [desktop, setDesktop] = useState({ topCollapsed: false, chatCollapsed: false });
  const [phone, setPhone] = useState({ lessonId, topCollapsed: true, chatCollapsed: false });
  if (phone.lessonId !== lessonId) setPhone({ lessonId, topCollapsed: true, chatCollapsed: false });
  const { topCollapsed, chatCollapsed } = mobile ? phone : desktop;
  function setTopCollapsed(collapsed: boolean) {
    if (mobile) setPhone(current => ({ ...current, topCollapsed: collapsed }));
    else setDesktop(current => ({ ...current, topCollapsed: collapsed }));
  }
  const setChatCollapsed = useCallback((collapsed: boolean) => {
    if (mobile) setPhone(current => ({ ...current, chatCollapsed: collapsed }));
    else setDesktop(current => ({ ...current, chatCollapsed: collapsed }));
  }, [mobile]);
  return { mobile, topCollapsed, setTopCollapsed, chatCollapsed, setChatCollapsed };
}
