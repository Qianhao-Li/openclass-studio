import { useLayoutEffect, useRef } from "react";

import type { ChatMessage } from "../../components/course-studio/history-utils";

export function useChatScroll(packageId: string, lessonId: string, messages: ChatMessage[], busy: boolean) {
  const area = useRef<HTMLDivElement>(null);
  const end = useRef<HTMLDivElement>(null);
  const previous = useRef<{ packageId: string; lessonId: string; live: boolean } | null>(null);
  const last = messages.at(-1);
  const live = busy || last?.status === "pending";

  useLayoutEffect(() => {
    const prior = previous.current;
    previous.current = { packageId, lessonId, live };
    if (prior?.packageId !== packageId || prior.lessonId !== lessonId) {
      if (area.current) area.current.scrollTop = 0;
      return;
    }
    // Saved history may arrive in several batches. Only an active turn and its
    // final reply should pull the reader down to the end of the conversation.
    if (live || prior.live) end.current?.scrollIntoView({ block: "end" });
  }, [packageId, lessonId, messages.length, last?.content, live]);

  return { area, end };
}
