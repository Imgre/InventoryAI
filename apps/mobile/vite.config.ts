import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import basicSsl from '@vitejs/plugin-basic-ssl'

const worker = readFileSync(new URL('./sw.js', import.meta.url), 'utf8')

export default defineConfig({
  plugins: [
    react(),
    basicSsl(),
    {
      name: 'inventory-offline-shell',
      apply: 'build',
      generateBundle(_, bundle) {
        const paths = ['/', '/favicon.svg', '/manifest.webmanifest',
          ...Object.keys(bundle).filter((file) => file.startsWith('assets/')).map((file) => '/' + file)]
        const version = createHash('sha256').update(worker).update(JSON.stringify(paths)).digest('hex').slice(0, 16)
        this.emitFile({
          type: 'asset',
          fileName: 'sw.js',
          source: `const CACHE = "inventory-${version}";\nconst PRECACHE = ${JSON.stringify(paths)};\n${worker}`,
        })
      },
    },
  ],
  server: {
    host: true,
    proxy: { '/api': { target: 'https://localhost:8443', secure: false } },
  },
})
