import { readFile, writeFile, mkdir, readdir, copyFile, unlink } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { join } from 'node:path';

const dist = fileURLToPath(new URL('../dist/demo/', import.meta.url));
const docs = fileURLToPath(new URL('../../docs/', import.meta.url));
const html = await readFile(join(dist, 'browser/index.html'), 'utf8');
if (!html.includes("connect-src 'none'") || /https?:\/\//.test(html)) throw Error('Unexpected demo policy');
await mkdir(docs, { recursive: true });
for (const f of await readdir(docs)) {
  if (/^(main|styles|chunk|polyfills)-[A-Z0-9]+\.(js|css)$/.test(f)) await unlink(join(docs, f));
}
for (const f of await readdir(join(dist, 'browser'))) {
  if (/\.(html|css|js)$/.test(f)) await copyFile(join(dist, 'browser', f), join(docs, f));
}
await copyFile(join(dist, '3rdpartylicenses.txt'), join(docs, '3rdpartylicenses.txt'));
await writeFile(join(docs, '.nojekyll'), '');
