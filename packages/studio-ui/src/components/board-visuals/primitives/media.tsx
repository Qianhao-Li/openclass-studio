import { useEffect, useRef, useState, type ReactNode, type SyntheticEvent } from "react";

export function mediaAllowed(src: string, kind: "image" | "audio" | "video") {
  if (/^blob:(?:null|https?:\/\/[^/]+)\/[a-zA-Z0-9-]+$/.test(src)) return true;
  const match =
    /^data:(image\/(?:png|jpeg|gif|webp)|audio\/(?:wav|mpeg|ogg|mp4|webm)|video\/(?:mp4|webm));base64,[A-Za-z0-9+/]/.exec(
      src,
    );
  return match?.[1].startsWith(kind + "/") ?? false;
}
export function Reserve({
  ratio = 16 / 9,
  children,
  busy = false,
}: {
  ratio?: number;
  children?: ReactNode;
  busy?: boolean;
}) {
  return (
    <div className="bp-reserve" style={{ aspectRatio: ratio }} aria-busy={busy}>
      {children}
    </div>
  );
}
type ImageProps = { src: string; alt: string; fit?: "contain" | "cover" };
export function Image(props: ImageProps) {
  return <LocalImage key={props.src} {...props} />;
}
function LocalImage({ src, alt, fit = "contain" }: ImageProps) {
  const [failed, setFailed] = useState(false);
  if (failed || !mediaAllowed(src, "image")) return <span className="bp-error">{alt}</span>;
  // Local data and blob sources must also work with no Next server.
  // eslint-disable-next-line @next/next/no-img-element
  return (
    <img className="bp-img" src={src} alt={alt} style={{ objectFit: fit }} onError={() => setFailed(true)} />
  );
}
export function timestamp(seconds: number) {
  if (!Number.isFinite(seconds) || seconds < 0) return "—";
  const whole = Math.floor(seconds);
  const padded = (n: number) => String(n).padStart(2, "0");
  return (
    (whole >= 3600 ? Math.floor(whole / 3600) + ":" : "") +
    padded(Math.floor(whole / 60) % 60) +
    ":" +
    padded(whole % 60)
  );
}
export function Time({ start, end, onSeek }: { start: number; end?: number; onSeek?: (s: number) => void }) {
  if (!Number.isFinite(start) || start < 0 || (end !== undefined && (!Number.isFinite(end) || end < start)))
    return <>—</>;
  const text = timestamp(start) + (end === undefined ? "" : "–" + timestamp(end));
  return onSeek ? (
    <button type="button" className="bp-ref" onClick={() => onSeek(start)}>
      {text}
    </button>
  ) : (
    <span className="bp-number">{text}</span>
  );
}
/** Resolve a local position into absolute media time, without crossing the clip. */
export function Seek(local: number, start: number, end: number) {
  if (![local, start, end].every(Number.isFinite) || start < 0 || end <= start)
    throw new RangeError("Invalid media range");
  return Math.max(start, Math.min(start + local, end));
}
type MediaProps = {
  src: string;
  label: string;
  start?: number;
  end?: number;
  position?: number;
  onTime?: (seconds: number) => void;
};
function LocalPlayer({
  src,
  label,
  start = 0,
  end,
  position,
  onTime,
  audio,
}: MediaProps & { audio: boolean }) {
  const [failed, setFailed] = useState(false);
  const media = useRef<HTMLMediaElement | null>(null);
  const [duration, setDuration] = useState<number>();
  const stop = end ?? duration;
  const kind = audio ? "audio" : "video";
  useEffect(() => {
    const el = media.current;
    if (
      el &&
      stop !== undefined &&
      Number.isFinite(stop) &&
      stop > start &&
      position !== undefined &&
      Number.isFinite(position)
    ) {
      el.currentTime = Seek(position, start, stop);
    }
  }, [start, stop, position, duration]);
  if (
    failed ||
    !mediaAllowed(src, kind) ||
    !Number.isFinite(start) ||
    start < 0 ||
    (end !== undefined && (!Number.isFinite(end) || end <= start))
  ) {
    return <span className="bp-error">{label}</span>;
  }
  function sync(e: SyntheticEvent<HTMLMediaElement>) {
    const el = e.currentTarget,
      limit = end ?? el.duration;
    if (!Number.isFinite(limit)) return;
    if (el.currentTime < start - 0.001) el.currentTime = start;
    if (el.currentTime >= limit) {
      el.pause();
      if (el.currentTime > limit + 0.001) el.currentTime = limit;
    }
    onTime?.(Math.max(0, Math.min(limit, el.currentTime) - start));
  }
  const attrs = {
    src,
    className: "bp-player",
    controls: true,
    preload: "metadata",
    "aria-label": label,
    onLoadedMetadata: (e: SyntheticEvent<HTMLMediaElement>) => {
      const el = e.currentTarget;
      if (start >= el.duration || (end !== undefined && end > el.duration + 0.001)) {
        setFailed(true);
        return;
      }
      el.currentTime = start;
      media.current = el;
      setDuration(el.duration);
    },
    onPlay: (e: SyntheticEvent<HTMLMediaElement>) => {
      const el = e.currentTarget;
      if (el.currentTime < start || el.currentTime >= (end ?? el.duration) - 0.001) el.currentTime = start;
    },
    onTimeUpdate: sync,
    onSeeked: sync,
    onError: () => setFailed(true),
  };
  return audio ? <audio {...attrs} /> : <video playsInline {...attrs} />;
}
export function Focus({
  trigger,
  label,
  close,
  children,
}: {
  trigger: ReactNode;
  label: string;
  close: string;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  return (
    <>
      <button
        type="button"
        aria-label={label}
        aria-haspopup="dialog"
        className="bp-focus"
        onClick={() => ref.current?.showModal()}
      >
        {trigger}
      </button>
      <dialog
        className="bp-dialog"
        ref={ref}
        aria-label={label}
        onClick={(e) => {
          if (e.target === e.currentTarget) ref.current?.close();
        }}
      >
        <div>
          <button className="bp-btn" type="button" aria-label={close} onClick={() => ref.current?.close()}>
            ×
          </button>
          {children}
        </div>
      </dialog>
    </>
  );
}

export function Sound(props: MediaProps) {
  return <LocalPlayer key={props.src + "#" + props.start + "-" + props.end} {...props} audio />;
}
export function Clip(props: MediaProps) {
  return <LocalPlayer key={props.src + "#" + props.start + "-" + props.end} {...props} audio={false} />;
}
