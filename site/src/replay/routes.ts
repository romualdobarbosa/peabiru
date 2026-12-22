/** A line in one direction, as `routes.json` has it. */
export interface Route {
  /** The whole number of the line, such as `1012-10`. */
  route_id: string;
  direction_id: number;
  /** Where it goes to, or null if the gold does not know. */
  headsign: string | null;
}

const downloads = new Map<string, Promise<Route[]>>();

/**
 * Returns the routes of `routes.json`, in the order that `HourTrips.routes` refers to.
 *
 * It is downloaded once, however many ask for it. If it fails, the next one to ask tries
 * again.
 */
export function loadRoutes(url: string): Promise<Route[]> {
  let download = downloads.get(url);
  if (!download) {
    download = fetchRoutes(url);
    downloads.set(url, download);
    download.catch(() => downloads.delete(url));
  }
  return download;
}

async function fetchRoutes(url: string): Promise<Route[]> {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`routes.json: HTTP ${response.status}`);
  const { routes } = (await response.json()) as { routes?: Route[] };
  if (!Array.isArray(routes)) throw new Error("routes.json has no routes");
  return routes;
}
