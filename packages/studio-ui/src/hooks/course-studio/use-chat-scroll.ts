import { useEffect, useLayoutEffect, useRef } from "react";

import type { ChatMessage } from "../../components/course-studio/history-utils";

export function useChatScroll(packageId: string, lessonId: string, messages: ChatMessage[], busy: boolean) {
  const area = useRef<HTMLDivElement>(null);
  const end = useRef<HTMLDivElement>(null);
  const opening = useRef(true);
  const lastContent = messages.at(-1)?.content;

  useLayoutEffect(() => {
    opening.current = true;
    if (area.current) area.current.scrollTop = 0;
  }, [packageId, lessonId]);

  // The first set of messages belongs to the saved lesson. Only follow subsequent updates.
  useEffect(() => {
    if (!opening.current) end.current?.scrollIntoView({ block: "end" });
    opening.current = false;
  }, [packageId, lessonId, messages.length, lastContent, busy]);

  return { area, end };
}
