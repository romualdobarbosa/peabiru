/** How long people wait, in seconds, and the share of buses that came too close or too late. */
export interface Waits {
  /** With the same buses, evenly spaced. */
  even_secs: number | null;
  average_secs: number | null;
  scheduled_secs: number | null;
  bunched_share: number | null;
  gap_share: number | null;
}

export interface LineWait {
  id: string;
  buses: number;
  even_secs: number;
  /** One for each of `waited_minutes`. Null where too few buses took that long. */
  remaining_secs: (number | null)[];
}

export interface ComparedLine extends Waits {
  speed_kmh: number | null;
  /** From 0h to 23h. */
  hourly_speed_kmh: (number | null)[];
}

export interface RankedLine {
  id: string;
  speed_kmh: number;
}

export type PeriodName = "day" | "night";

export interface Period {
  /** The last one is not included. */
  hours: [number, number];
  /** Only the ones with enough buses to tell the wait. */
  lines: LineWait[];
}

export interface BusCount {
  /** In São Paulo, as in "08:27". */
  time: string;
  buses: number;
}

/** `statistics.json`, which `src/peabiru/replay/statistics.py` writes. */
export interface Statistics {
  waited_minutes: number[];
  city: Waits;
  periods: Record<PeriodName, Period>;
  compared: Record<string, ComparedLine>;
  fleet: {
    distance_km: number;
    ranked_lines: number;
    slowest: RankedLine | null;
    fastest: RankedLine | null;
    /** When the most and the fewest buses were on the move at the same time. */
    most: BusCount;
    fewest: BusCount;
  };
}

export async function loadStatistics(url: string): Promise<Statistics> {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`statistics.json: HTTP ${response.status}`);
  const statistics = (await response.json()) as Statistics;
  if (!statistics.periods?.day.lines.length) throw new Error("statistics.json has no lines");
  return statistics;
}
