import { formatCount, formatMeasure } from "../panel/format";
import type { HourIndicators } from "../replay/indicators";
import type { BusCount, LineWait } from "./data";

const EARTH_KM = 40_075;

const whole = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 0 });

export function minutesText(secs: number): string {
  const minutes = Math.round(secs / 60);
  if (minutes === 0) return "menos de 1 minuto";
  return minutes === 1 ? "1 minuto" : `${minutes} minutos`;
}

/** The answer for a line and a wait, in a sentence that makes sense away from the page. */
export function answerText({ id, remaining_secs }: LineWait, waited: number): string {
  const left = remaining_secs[waited] ?? null;
  if (left === null) {
    return `Poucos ônibus da ${id} demoraram mais de ${minutesText(60 * waited)}, então não dá pra fazer essa conta.`;
  }
  if (waited === 0) return `Quem chega agora no ponto da ${id} espera, em média, ${minutesText(left)}.`;
  const verb = Math.round(left / 60) <= 1 ? "falta" : "faltam";
  return `Depois de ${minutesText(60 * waited)} esperando a ${id}, ainda ${verb}, em média, ${minutesText(left)}.`;
}

/** For a line that has no wait in a period. */
export function missingText(id: string, isNight: boolean): string {
  const when = isNight ? "de madrugada" : "de dia";
  return `Passou pouco ônibus da ${id} ${when}, então não dá pra fazer essa conta.`;
}

/** Compares the wait that is left with the one at the start, both as the page shows them. */
export function changeText({ remaining_secs }: LineWait, waited: number): string {
  const left = remaining_secs[waited] ?? null;
  const start = remaining_secs[0] ?? null;
  if (left === null || start === null || waited === 0) return "";
  const gain = Math.round(start / 60) - Math.round(left / 60);
  const began = `Quando você chegou, a média era ${minutesText(start)}.`;
  if (gain === 0) return `${began} Esperou e continua na mesma.`;
  if (gain < 0) return `${began} Esperou e ficou pior.`;
  return `${began} Esperar ${minutesText(60 * waited)} tirou ${minutesText(60 * gain)} da conta.`;
}

export interface CityChange {
  /** Lines with a value at that wait. */
  lines: number;
  /** The ones where less is left than at the start. */
  shorter: number;
  /** The seconds that the wait took from what was left, at the median line. */
  medianGain: number;
}

/** Looks at what a wait changes in every line that has a value for it. */
export function cityChange(lines: LineWait[], waited: number): CityChange | null {
  const gains = lines
    .flatMap(({ remaining_secs: secs }) => {
      const [start, left] = [secs[0] ?? null, secs[waited] ?? null];
      return start === null || left === null ? [] : [start - left];
    })
    .sort((a, b) => a - b);
  if (gains.length === 0) return null;
  const middle = gains.length >> 1;
  return {
    lines: gains.length,
    shorter: gains.filter((gain) => gain > 0).length,
    medianGain:
      gains.length % 2 ? gains[middle]! : (gains[middle - 1]! + gains[middle]!) / 2,
  };
}

export function cityText(change: CityChange | null, waited: number): string {
  if (!change) return "";
  const taken = formatMeasure(change.medianGain / 60, "min");
  const lines = formatCount(change.lines);
  const which =
    change.shorter === change.lines ? `todas as ${lines}` : `${formatCount(change.shorter)} das ${lines}`;
  return `Em ${which} linhas que deu pra medir, falta mesmo menos depois de ${waited} minutos no ponto. Só que, em metade das linhas, esses ${waited} minutos tiram no máximo ${taken} do que falta.`;
}

/** Says in how many hours the corridors were faster. */
export function corridorText({ faster, hours }: { faster: number; hours: number }): string {
  const rest = "o ônibus andou mais rápido dentro do corredor do que fora.";
  if (faster === hours) return `Em todas as ${hours} horas medidas, ${rest}`;
  return `Em ${faster} das ${hours} horas medidas, ${rest}`;
}

/** Counts the hours in which buses ran faster inside the corridors than outside. */
export function corridorHours(hours: HourIndicators[]): { faster: number; hours: number } {
  const known = hours.filter(
    (hour) => hour.corridor_speed_kmh !== null && hour.outside_corridor_speed_kmh !== null,
  );
  const faster = known.filter(
    (hour) => hour.corridor_speed_kmh! > hour.outside_corridor_speed_kmh!,
  );
  return { faster: faster.length, hours: known.length };
}

export function slowestHour(hours: HourIndicators[]): HourIndicators | null {
  const known = hours.filter(({ speed_kmh }) => speed_kmh !== null);
  return known.reduce<HourIndicators | null>(
    (slowest, hour) => (slowest && slowest.speed_kmh! <= hour.speed_kmh! ? slowest : hour),
    null,
  );
}

/** Whole laps, as the distance is the least that the fleet ran. */
export function earthLaps(distanceKm: number): string {
  return whole.format(Math.floor(distanceKm / EARTH_KM));
}

/** The count to the nearest hundred, as in the map, and the minute. */
export function busesText({ time, buses }: BusCount): string {
  const [hour, minute] = time.split(":");
  const clock = `${Number(hour)}h${minute === "00" ? "" : minute}`;
  const about = formatCount(Math.round(buses / 100) * 100);
  return `cerca de ${about} ônibus ao mesmo tempo, ${Number(hour) < 2 ? "à" : "às"} ${clock}`;
}

export function percentText(share: number | null): string {
  return share === null ? "sem dado" : `${whole.format(100 * share)}%`;
}
