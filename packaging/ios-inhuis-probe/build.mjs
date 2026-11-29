import { mkdir, copyFile } from 'node:fs/promises'
await mkdir('dist', { recursive: true })
await Promise.all(['index.html','probe.mjs','app.mjs','style.css'].map(file => copyFile(file, 'dist/' + file)))
