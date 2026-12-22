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

/** Says what a speed of the replay does, in seconds of the run for each real second. */
export function formatSpeed(speed: number): string {
  const minutes = speed / 60;
  return `Cada segundo na tela vale ${minutes} ${minutes === 1 ? "minuto" : "minutos"} do dia`;
}

export function formatHour(hour: number): string {
  return `${hour}h`;
}

/** The hour after "ônibus" or "médias", as in "das 14h". */
export function ofHour(hour: number): string {
  return `${hour < 2 ? "da" : "das"} ${formatHour(hour)}`;
}
