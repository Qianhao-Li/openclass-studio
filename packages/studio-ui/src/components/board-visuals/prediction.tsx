import { useId, useState, type FormEvent } from "react";
import { z } from "zod/v4";

const label = z.string().trim().min(1).max(180);
const text = z.string().trim().min(1).max(1600);
export const quizSchema = z.object({
  kind: z.literal("quiz"),
  questions: z.array(z.object({
    id: z.string().regex(/^[A-Za-z][A-Za-z0-9_-]{0,63}$/),
    prompt: text, choices: z.array(label).min(2).max(6).refine(xs => new Set(xs).size === xs.length),
    answer: z.number().int().nonnegative(), explanation: text,
  }).refine(q => q.answer < q.choices.length)).length(1),
  locale: z.string().optional(),
});
export const translations = {
  en: {submit: "Submit", retry: "Try again", answer: "Correct answer", score: "Score"},
  zh: {submit: "提交", retry: "重试", answer: "正确答案", score: "得分"},
  fr: {submit: "Valider", retry: "Réessayer", answer: "Bonne réponse", score: "Score"},
};

export function Quiz({ data, labels }: { data: z.infer<typeof quizSchema>; labels: typeof translations.en }) {
  const prefix = useId(),
    [answers, setAnswers] = useState<Record<string, number>>({}),
    [submitted, setSubmitted] = useState(false);
  const complete = data.questions.every((q) => Object.hasOwn(answers, q.id));
  const score = data.questions.filter((q) => q.answer === answers[q.id]).length;
  function submit(event: FormEvent) {
    event.preventDefault();
    if (complete) setSubmitted(true);
  }
  return (
    <form onSubmit={submit}>
      {data.questions.map((q, i) => (
        <fieldset key={q.id} disabled={submitted}>
          <legend>
            {i + 1}. {q.prompt}
          </legend>
          {q.choices.map((choice, j) => (
            <label className="oc-choice" key={choice}>
              <input
                type="radio"
                name={prefix + q.id}
                checked={answers[q.id] === j}
                onChange={() => setAnswers((old) => ({ ...old, [q.id]: j }))}
              />
              {choice}
            </label>
          ))}
          {submitted && (
            <p className="oc-explanation">
              {q.answer === answers[q.id] ? "✓" : "✗"} {labels.answer} · {q.choices[q.answer]}
              <br />
              {q.explanation}
            </p>
          )}
        </fieldset>
      ))}
      <div className="oc-activity-actions">
        <button type="button" disabled={!complete || submitted} onClick={() => setSubmitted(true)}>
          {labels.submit}
        </button>
        <button
          type="button"
          onClick={() => {
            setAnswers({});
            setSubmitted(false);
          }}
        >
          {labels.retry}
        </button>
        <output aria-live="polite">
          {submitted ? labels.score + " " + score + " / " + data.questions.length : ""}
        </output>
      </div>
    </form>
  );
}
