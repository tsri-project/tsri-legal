import fs from 'node:fs';
import path from 'node:path';
import { execSync } from 'node:child_process';

console.log('1. Building Vite React portal...');
execSync('npx vite build', { stdio: 'inherit' });

console.log('2. Preserving portal as dist/portal.html...');
if (fs.existsSync('dist/index.html')) {
  fs.copyFileSync('dist/index.html', 'dist/portal.html');
}

console.log('3. Copying updated TSRI Legal Search (100 items) & PWA assets to dist...');
fs.copyFileSync('tsri-legal-search-antigravity/index.html', 'dist/index.html');
for (const asset of ['favicon.png', 'manifest.json', 'sw.js']) {
  const src = `tsri-legal-search-antigravity/${asset}`;
  if (fs.existsSync(src)) {
    fs.copyFileSync(src, `dist/${asset}`);
  }
}

console.log('4. Copying data and docs to dist...');
if (fs.existsSync('tsri-legal-search-antigravity/data')) {
  fs.cpSync('tsri-legal-search-antigravity/data', 'dist/data', { recursive: true });
}
if (fs.existsSync('tsri-legal-search-antigravity/docs')) {
  fs.cpSync('tsri-legal-search-antigravity/docs', 'dist/docs', { recursive: true });
}

console.log('✨ Build & sync completed successfully!');
