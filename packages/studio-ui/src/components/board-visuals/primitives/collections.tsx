import { useState, type ReactNode } from "react";
import { Box, Grid, Row, Stack, Dot, Label, Note, type Tone, type Content } from "./content";
import { Button, Slider } from "./controls";
import { Metric, Track, Fill, Slot } from "./values";
import { timestamp } from "./media";

export function Scroll({ children, label, height = 120 }: Content & { label: string; height?: number }) {
  return (
    <div
      role="region"
      aria-label={label}
      tabIndex={0}
      style={{ maxHeight: height, overflow: "auto", paddingInlineEnd: 6 }}
    >
      {children}
    </div>
  );
}
export function Carousel({
  label,
  items,
  previous,
  next,
}: {
  label: string;
  items: readonly { id: string; view: ReactNode }[];
  previous: string;
  next: string;
}) {
  const [selected, set] = useState<string>();
  const idx = Math.max(
    0,
    items.findIndex((e) => e.id === selected),
  );
  if (!items.length) return null;
  return (
    <div role="region" aria-label={label}>
      <Stack>
        <div key={items[idx].id}>{items[idx].view}</div>
        <Row spread>
          <Button label={previous} disabled={!idx} onClick={() => set(items[idx - 1].id)}>
            ←
          </Button>
          <span aria-live="polite">
            {idx + 1} / {items.length}
          </span>
          <Button label={next} disabled={idx + 1 === items.length} onClick={() => set(items[idx + 1].id)}>
            →
          </Button>
        </Row>
      </Stack>
    </div>
  );
}
type Item = { label: string; color: Tone };
export function Legend({ items }: { items: readonly Item[] }) {
  return (
    <Row wrap gap={14}>
      {items.map(({ label, color }) => (
        <Row key={label} gap={5}>
          <Dot color={color} />
          <Label>{label}</Label>
        </Row>
      ))}
    </Row>
  );
}
export function CompositionBar({ items }: { items: readonly (Item & { value: number })[] }) {
  const total = items.reduce((s, i) => s + i.value, 0);
  if (!Number.isFinite(total) || total <= 0 || items.some((i) => i.value < 0)) return <>—</>;
  const ends = [0];
  for (const item of items) ends.push(ends[ends.length - 1] + item.value / total);
  return (
    <Track height={13} label={items.map((i) => i.label + " " + i.value).join(", ")}>
      {items.map((item, i) => (
        <Fill key={item.label} from={ends[i]} to={ends[i + 1]} color={item.color} />
      ))}
    </Track>
  );
}
export function UnitGrid({
  total,
  filled,
  columns = 10,
  label,
  color = "teal",
}: {
  total: number;
  filled: number;
  columns?: number;
  label: string;
  color?: Tone;
}) {
  if (
    ![total, filled, columns].every(Number.isInteger) ||
    filled < 0 ||
    filled > total ||
    total < 1 ||
    total > 2048 ||
    columns < 1 ||
    columns > total
  )
    return <>—</>;
  return (
    <div role="img" aria-label={label + " " + filled + " / " + total}>
      <Grid columns={columns} gap={4}>
        {Array.from({ length: total }, (_, i) => (
          <Slot key={i} active={i < filled} color={color} />
        ))}
      </Grid>
    </div>
  );
}
export function MetricGrid({
  items,
}: {
  items: readonly { label: string; value: number | null; unit?: string }[];
}) {
  return (
    <Grid min={100}>
      {items.map((item) => (
        <Box key={item.label} color="muted" pad={9}>
          <Metric {...item} />
        </Box>
      ))}
    </Grid>
  );
}
export function Timeline({
  time,
  duration,
  label,
  onSeek,
}: {
  time: number;
  duration: number;
  label: string;
  onSeek: (time: number) => void;
}) {
  return (
    <Stack gap={3}>
      <Slider
        min={0}
        max={duration}
        step={duration / 1000}
        value={time}
        onChange={onSeek}
        label={label}
        valueText={timestamp(time)}
      />
      <Row spread>
        <Note>{timestamp(time)}</Note>
        <Note>{timestamp(duration)}</Note>
      </Row>
    </Stack>
  );
}
