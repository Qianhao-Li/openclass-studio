/** A first-party answer sheet for saved text quizzes. The opaque frame has no account or network access. */
type Question = {
  id: string;
  prompt: string;
  choices: string[];
  answer: number;
  explanation: string;
  hint?: string;
};
type Answer = { question_id: string; choice: number; hint_used: boolean };
type Reply = { saved: number };
type Requester = <T>(path: string, init?: RequestInit) => Promise<T>;
export function quizTransport(
  request: Requester,
  lesson: string,
  artifact: string,
  component: string,
  current: () => boolean,
) {
  function send<T>(action: string, fields: Record<string, unknown>) {
    if (!current()) throw Error("Reopen the current lesson.");
    return request<T>(
      "/api/learner/lessons/" + encodeURIComponent(lesson) + "/" + action,
      {
        method: "POST",
        body: JSON.stringify({
          ...fields,
          component_id: component,
          artifact_hash: artifact,
          timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
          language: document.documentElement.lang || "en",
        }),
      },
    );
  }
  return {
    save: (answers: Answer[], request_id: string) =>
      send<Reply>("quiz-answers", { answers, request_id }),
    hint: (question_id: string) =>
      send<{ hint: string }>("quiz-hints", { question_id }),
  };
}
export type QuizPost = ReturnType<typeof quizTransport>;
const strings = {
  en: [
    "Submit",
    "Try again",
    "Score",
    "Show a hint",
    "Saving…",
    "Saved to learning history",
    "Retry saving",
    "Correct answer",
  ],
  zh: [
    "提交",
    "再试一次",
    "得分",
    "查看提示",
    "正在保存…",
    "已保存到学习记录",
    "重试保存",
    "正确答案",
  ],
  fr: [
    "Valider",
    "Réessayer",
    "Score",
    "Voir un indice",
    "Enregistrement…",
    "Enregistré dans l’historique",
    "Réessayer l’enregistrement",
    "Bonne réponse",
  ],
};
const escape = (s: string) =>
  s.replace(
    /[&<>"']/g,
    (ch) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        ch
      ]!,
  );
const css =
  "html,body{margin:0;color:#292524;background:transparent;font:14px/1.5 system-ui,sans-serif}form{padding:10px 12px}fieldset{border:1px solid #d6d3d1;border-radius:8px;margin:0 0 12px;padding:8px 12px}legend{font-weight:600;padding:0 4px}label{display:block;padding:3px 0;cursor:pointer}input{margin-right:8px}button{font:inherit;cursor:pointer;border:1px solid #a8a29e;border-radius:6px;background:white;color:inherit;padding:4px 10px;margin:2px 8px 2px 0}button:disabled{opacity:.55}details{margin:6px 0}output{display:block;margin-top:4px}p{margin:5px 0;overflow-wrap:anywhere}";
const behavior = `
const { channel, questions, labels } = JSON.parse(
  document.querySelector("#config").textContent,
);
const form = document.querySelector("form"),
  groups = [...form.querySelectorAll("fieldset")];
const send = (type, data = {}) =>
  parent.postMessage({ type, channel, ...data }, "*");
const submit = form.querySelector("[data-submit]"),
  retry = form.querySelector("[data-retry]"),
  status = form.querySelector("[role=status]"),
  score = form.querySelector("output");
let answers = null,
  attempt = "",
  saved = false,
  busy = false;
let waiting = "";
const hints = new Set();
const selected = () =>
  groups.map((g, i) => ({
    question_id: questions[i].id,
    choice: [...g.querySelectorAll("input")].findIndex((x) => x.checked),
    hint_used: hints.has(i),
  }));
function state() {
  submit.disabled =
    busy || !!waiting || saved || selected().some((a) => a.choice < 0);
  retry.hidden = !saved;
  groups.forEach((g) => (g.disabled = !!answers));
}
form.addEventListener("change", state);
groups.forEach((g, i) =>
  g.querySelector("[data-hint]")?.addEventListener("click", () => {
    if (waiting || busy || saved || hints.has(i)) return;
    waiting = questions[i].id;
    status.textContent = labels[4];
    state();
    send("classroom_hint", { id: waiting });
  }),
);
form.addEventListener("submit", (e) => e.preventDefault());
submit.addEventListener("click", () => {
  if (waiting || busy || saved || selected().some((a) => a.choice < 0)) return;
  if (!answers) {
    answers = selected();
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    bytes[6] = (bytes[6] & 15) | 64;
    bytes[8] = (bytes[8] & 63) | 128;
    const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join(
      "",
    );
    attempt = [
      hex.slice(0, 8),
      hex.slice(8, 12),
      hex.slice(12, 16),
      hex.slice(16, 20),
      hex.slice(20),
    ].join("-");
  }
  busy = true;
  status.textContent = labels[4];
  state();
  send("classroom_answers", { answers, attempt });
});
retry.onclick = () => {
  form.reset();
  answers = null;
  attempt = "";
  saved = false;
  hints.clear();
  groups.forEach((g) => {
    g.querySelector("p[data-feedback]").hidden = true;
    const h = g.querySelector("[data-hint-text]");
    if (h) h.hidden = true;
    const b = g.querySelector("[data-hint]");
    if (b) b.disabled = false;
  });
  score.textContent = "";
  status.textContent = "";
  submit.textContent = labels[0];
  state();
};
const reading = () => ({
  text: document.body.innerText.slice(0, 64000),
  incomplete: false,
});
addEventListener("message", (e) => {
  if (e.source !== parent || e.data?.channel !== channel) return;
  if (e.data.type === "openclass-reading-snapshot" && e.ports[0]) {
    e.ports[0].postMessage(reading());
    e.ports[0].close();
    return;
  }
  if (
    e.data.type === "classroom_hint_result" &&
    waiting &&
    e.data.id === waiting
  ) {
    const i = questions.findIndex((x) => x.id === waiting);
    waiting = "";
    state();
    const g = groups[i];
    if (e.data.ok) {
      hints.add(i);
      g.querySelector("[data-hint]").disabled = true;
      const h = g.querySelector("[data-hint-text]");
      h.textContent = e.data.hint;
      h.hidden = false;
      status.textContent = "";
    } else status.textContent = e.data.message || labels[6];
    return;
  }
  if (e.data.type !== "classroom_saved" || e.data.attempt !== attempt) return;
  busy = false;
  saved = e.data.ok === true;
  if (saved) {
    let n = 0;
    answers.forEach((a, i) => {
      const correct = a.choice === questions[i].answer;
      if (correct) n++;
      const p = groups[i].querySelector("p[data-feedback]");
      p.textContent =
        (correct ? "✓ " : "✗ ") +
        labels[7] +
        " · " +
        questions[i].choices[questions[i].answer] +
        " — " +
        questions[i].explanation;
      p.hidden = false;
    });
    score.textContent = labels[2] + " " + n + " / " + questions.length;
    status.textContent = labels[5];
    send("board_reading", { view: reading() });
  } else {
    submit.textContent = labels[6];
    status.textContent = e.data.message || labels[6];
  }
  state();
});
new ResizeObserver(() =>
  send("layout", { height: form.offsetHeight + 8 }),
).observe(form);
state();
send("ready");
`;

export function classroomQuiz(
  frame: HTMLIFrameElement,
  raw: unknown,
  channel: string,
  signal: AbortSignal,
  post: QuizPost,
): string | undefined {
  const spec = raw as
    | {
        engine?: string;
        payload?: { kind?: string; questions?: Question[]; locale?: string };
      }
    | undefined;
  const q = spec?.payload?.questions;
  if (
    spec?.engine !== "activity" ||
    spec.payload?.kind !== "quiz" ||
    !Array.isArray(q) ||
    !q.length ||
    q.length > 64 ||
    !q.every(
      (x) =>
        typeof x.id === "string" &&
        typeof x.prompt === "string" &&
        typeof x.explanation === "string" &&
        Array.isArray(x.choices) &&
        x.choices.every((v) => typeof v === "string") &&
        Number.isInteger(x.answer) &&
        x.answer >= 0 &&
        x.answer < x.choices.length &&
        (x.hint === undefined || typeof x.hint === "string"),
    )
  )
    return;
  const lang = (
    document.documentElement.lang ||
    spec.payload.locale ||
    "en"
  ).split("-")[0];
  const labels = strings[lang as keyof typeof strings] ?? strings.en;
  const nonce = crypto.randomUUID();
  const settings = JSON.stringify({ channel, questions: q, labels }).replace(
    /</g,
    "\\u003c",
  );
  const form = q
    .map(
      (x, i) =>
        "<fieldset><legend>" +
        (i + 1) +
        ". " +
        escape(x.prompt) +
        "</legend>" +
        x.choices
          .map(
            (v) =>
              '<label><input type="radio" name="q' +
              i +
              '">' +
              escape(v) +
              "</label>",
          )
          .join("") +
        (x.hint
          ? '<button type="button" data-hint>' +
            labels[3] +
            "</button><p data-hint-text hidden></p>"
          : "") +
        "<p data-feedback hidden></p></fieldset>",
    )
    .join("");
  let pending = false;
  window.addEventListener(
    "message",
    async (e) => {
      if (
        e.source !== frame.contentWindow ||
        e.origin !== "null" ||
        e.data?.channel !== channel ||
        pending
      )
        return;
      if (e.data.type === "classroom_hint") {
        const id = e.data.id;
        if (!q.some((x) => x.id === id && x.hint)) return;
        pending = true;
        try {
          const { hint } = await post.hint(id);
          if (!signal.aborted)
            frame.contentWindow?.postMessage(
              { type: "classroom_hint_result", channel, id, ok: true, hint },
              "*",
            );
        } catch (error) {
          if (!signal.aborted)
            frame.contentWindow?.postMessage(
              {
                type: "classroom_hint_result",
                channel,
                id,
                ok: false,
                message: error instanceof Error ? error.message : labels[6],
              },
              "*",
            );
        } finally {
          pending = false;
        }
        return;
      }
      if (e.data.type !== "classroom_answers") return;
      const { answers, attempt } = e.data;
      if (
        typeof attempt !== "string" ||
        !Array.isArray(answers) ||
        answers.length !== q.length ||
        !answers.every(
          (a, i) =>
            a?.question_id === q[i].id &&
            typeof a.hint_used === "boolean" &&
            Number.isInteger(a.choice) &&
            a.choice >= 0 &&
            a.choice < q[i].choices.length,
        )
      )
        return;
      pending = true;
      try {
        const result = await post.save(answers, attempt);
        if (!signal.aborted)
          frame.contentWindow?.postMessage(
            {
              type: "classroom_saved",
              channel,
              attempt,
              ok: result.saved === q.length,
            },
            "*",
          );
      } catch (error) {
        if (!signal.aborted)
          frame.contentWindow?.postMessage(
            {
              type: "classroom_saved",
              channel,
              attempt,
              ok: false,
              message: error instanceof Error ? error.message : labels[6],
            },
            "*",
          );
      } finally {
        pending = false;
      }
    },
    { signal },
  );
  return (
    '<!doctype html><html lang="' +
    escape(lang) +
    '"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; script-src \'nonce-' +
    nonce +
    "'; style-src 'unsafe-inline'; form-action 'none'\"><style>" +
    css +
    "</style></head><body><form>" +
    form +
    '<button type="button" data-submit disabled>' +
    labels[0] +
    '</button><button type="button" data-retry hidden>' +
    labels[1] +
    '</button><output></output><span role="status"></span></form>' +
    '<script type="application/json" id="config">' +
    settings +
    '</script><script nonce="' +
    nonce +
    '">' +
    behavior +
    "</script></body></html>"
  );
}
