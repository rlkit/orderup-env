import { readdir, readFile, stat } from "node:fs/promises";
import path from "node:path";
import { connection } from "next/server";
import type { Episode } from "./model";

// Episode logs and the menu live at the repo root; the app runs from apps/web.
const DATA_DIR = process.env.ORDERAGENT_DATA_DIR ?? path.resolve(/* turbopackIgnore: true */ process.cwd(), "../../data");
const EPISODES_DIR = process.env.ORDERAGENT_EPISODES_DIR ?? path.join(DATA_DIR, "episodes");

const cache = new Map<string, { stamp: string; episodes: Episode[] }>();

/** Every episode from every run-*.jsonl log, oldest run first. Read on each request. */
export async function loadEpisodes(): Promise<Episode[]> {
  await connection();
  let files: string[];
  try {
    files = (await readdir(EPISODES_DIR)).filter((f) => /^run-.*\.jsonl$/.test(f)).sort();
  } catch {
    return [];
  }
  const episodes: Episode[] = [];
  for (const file of files) {
    const full = path.join(EPISODES_DIR, file);
    const info = await stat(full);
    const stamp = `${info.size}:${info.mtimeMs}`;
    let cached = cache.get(full);
    if (!cached || cached.stamp !== stamp) {
      // Parse a log again only when it has changed; large runs are slow to parse.
      const run = file.replace(/^run-/, "").replace(/\.jsonl$/, "");
      const parsed: Episode[] = [];
      for (const line of (await readFile(full, "utf8")).split("\n")) {
        if (!line.trim()) continue;
        try {
          parsed.push({ ...(JSON.parse(line) as Omit<Episode, "run">), run });
        } catch {
          // A line still being written by a running job; skip it.
        }
      }
      cached = { stamp, episodes: parsed };
      cache.set(full, cached);
    }
    episodes.push(...cached.episodes);
  }
  return episodes;
}

export async function loadItemNames(): Promise<Record<string, string>> {
  try {
    const menu = JSON.parse(await readFile(path.join(DATA_DIR, "menu.json"), "utf8")) as {
      items: { id: string; name: string }[];
    };
    return Object.fromEntries(menu.items.map((item) => [item.id, item.name]));
  } catch {
    return {};
  }
}
