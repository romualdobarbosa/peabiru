export const NO_DATA = "sem dado";

const count = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 0 });
const measure = new Intl.NumberFormat("pt-BR", {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});

export function formatCount(value: number): string {
  return count.format(value);
}

/** One decimal and the unit. An hour without data says so, and is never a zero. */
export function formatMeasure(value: number | null, unit: string): string {
  return value === null ? NO_DATA : `${measure.format(value)} ${unit}`;
}

export function formatHour(hour: number): string {
  return `${hour}h`;
}

/** The hour after "ônibus" or "médias", as in "das 14h". */
export function ofHour(hour: number): string {
  return `${hour < 2 ? "da" : "das"} ${formatHour(hour)}`;
}
