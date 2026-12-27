const fs = require('node:fs');
const path = require('node:path');
const root = path.resolve(__dirname, '..');
const dir = path.join(root, 'frontend', 'lib');
fs.mkdirSync(dir, { recursive: true });
fs.copyFileSync(path.join(root, 'node_modules', 'chart.js', 'dist', 'chart.umd.js'), path.join(dir, 'chart.umd.min.js'));
