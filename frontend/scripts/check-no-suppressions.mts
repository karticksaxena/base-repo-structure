import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

const FORBIDDEN = /(?:oxlint|eslint)-disable|@ts-(?:ignore|nocheck|expect-error)/;
const EXTENSIONS = /\.(?:ts|tsx|js|jsx|mts|mjs|cts|cjs)$/;
const BANNED_JS = /\.(?:js|jsx)$/;
const hits: string[] = [];

function walk(dir: string): void {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = join(dir, entry.name);
    if (entry.isDirectory()) {
      walk(full);
    } else if (BANNED_JS.test(entry.name)) {
      hits.push(`${full}: .js/.jsx files are banned in src/ (use .ts/.tsx)`);
    } else if (EXTENSIONS.test(entry.name)) {
      const lines = readFileSync(full, 'utf8').split('\n');
      for (const [idx, line] of lines.entries()) {
        if (FORBIDDEN.test(line)) {
          hits.push(`${full}:${String(idx + 1)}: ${line.trim()}`);
        }
      }
    }
  }
}

walk('src');
if (hits.length > 0) {
  process.stderr.write(`Lint/type policy violations:\n${hits.join('\n')}\n`);
  process.exit(1);
}
