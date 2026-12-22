/** The indicators of the whole city in an hour of the day. Without data they are null. */
export interface HourIndicators {
  /** Hour of the day in São Paulo, from 0 to 23. */
  hour: number;
  speed_kmh: number | null;
  corridor_speed_kmh: number | null;
  outside_corridor_speed_kmh: number | null;
  average_wait_secs: number | null;
  scheduled_wait_secs: number | null;
}

/** `indicators.json`, which `src/peabiru/replay/indicators.py` writes. */
export interface Indicators {
  /** The 24 hours, each at the index of its own hour. */
  hours: HourIndicators[];
}

export async function loadIndicators(url: string): Promise<Indicators> {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`indicators.json: HTTP ${response.status}`);
  const indicators = (await response.json()) as Indicators;
  const { hours } = indicators;
  if (hours?.length !== 24 || hours.some(({ hour }, i) => hour !== i)) {
    throw new Error("indicators.json does not have the 24 hours in order");
  }
  return indicators;
}
