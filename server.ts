import 'dotenv/config';
import express from 'express';
import type { Request, Response } from 'express';
import fs from 'node:fs';
import path from 'node:path';
import { createServer as createViteServer } from 'vite';

const app = express();
const ALLOWED_SOURCE_ROOTS = ['telegram_bot', 'android_app', '.github', 'tests', 'docs'];

function listFilesRecursive(baseDir: string, rootLabel: string): string[] {
  if (!fs.existsSync(baseDir)) return [];
  const results: string[] = [];
  const entries = fs.readdirSync(baseDir, { withFileTypes: true });
  for (const entry of entries) {
    if (entry.name === '__pycache__' || entry.name === '.gradle' || entry.name === 'build') continue;
    const full = path.join(baseDir, entry.name);
    const rel = `${rootLabel}/${entry.name}`;
    if (entry.isDirectory()) {
      results.push(...listFilesRecursive(full, rel));
    } else {
      results.push(rel);
    }
  }
  return results;
}

app.get('/api/source/tree', (_req: Request, res: Response) => {
  const files: string[] = [];
  for (const root of ALLOWED_SOURCE_ROOTS) {
    const abs = path.resolve(process.cwd(), root);
    files.push(...listFilesRecursive(abs, root));
  }
  res.json({ files: files.sort() });
});

app.get('/api/source/file', (req: Request, res: Response) => {
  const relPath = String(req.query.path ?? '');
  if (!relPath || relPath.includes('..')) {
    res.status(400).json({ error: 'Invalid file path.' });
    return;
  }
  const topRoot = relPath.split('/')[0];
  if (!ALLOWED_SOURCE_ROOTS.includes(topRoot)) {
    res.status(403).json({ error: 'Access denied.' });
    return;
  }
  const rootDir = path.resolve(process.cwd(), topRoot);
  const resolved = path.resolve(process.cwd(), relPath);
  if (!resolved.startsWith(rootDir + path.sep) && resolved !== rootDir) {
    res.status(403).json({ error: 'Path traversal blocked.' });
    return;
  }
  if (!fs.existsSync(resolved) || fs.statSync(resolved).isDirectory()) {
    res.status(404).json({ error: 'File not found.' });
    return;
  }
  res.json({ path: relPath, content: fs.readFileSync(resolved, 'utf8') });
});

async function startServer(): Promise<void> {
  const PORT = Number(process.env.PORT ?? 3000);
  if (process.env.NODE_ENV !== 'production') {
    const vite = await createViteServer({
      server: { middlewareMode: true },
      appType: 'spa',
    });
    app.use(vite.middlewares);
  } else {
    const distPath = path.resolve(process.cwd(), 'dist');
    app.use(express.static(distPath));
    app.get('*', (_req: Request, res: Response) => {
      res.sendFile(path.join(distPath, 'index.html'));
    });
  }
  app.listen(PORT, '0.0.0.0', () => {
    console.log(`Source viewer running on http://0.0.0.0:${PORT}`);
  });
}

void startServer();
