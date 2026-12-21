import { build } from 'vite'
import vue from '@vitejs/plugin-vue'
import { mkdir, readFile, writeFile } from 'node:fs/promises'
import { createHash } from 'node:crypto'

async function bundle(entry, format) {
  const result = await build({
    configFile: false, plugins: [vue()], publicDir: false, logLevel: 'error',
    define: { 'process.env.NODE_ENV': '"production"' },
    build: { target:'es2022', write:false, cssCodeSplit:false, minify:true,
      lib: { entry:'src/lab/' + entry + '.ts', name:'Aegis', formats:[format] },
      rolldownOptions: { external: [/^node:/] },
    },
  })
  const outputs = (Array.isArray(result) ? result[0] : result).output
  const chunks = outputs.filter(o => o.type === 'chunk')
  const styles = outputs.filter(o => o.type === 'asset' && o.fileName.endsWith('.css'))
  if (chunks.length !== 1 || chunks.length + styles.length !== outputs.length ||
      (format === 'iife' && (chunks[0].imports.length || !styles.length))) throw Error('Unexpected external asset')
  return { js: chunks[0].code, css: styles.map(s => s.source).join('\n') }
}

const { js, css } = await bundle('standalone','iife')
const cli = await bundle('cli','es')
const notices = (await Promise.all(['../LICENSE','../NOTICE','public/third-party-notices.txt'].map(p => readFile(p,'utf8')))).join('\n')
const escape = text => text.replaceAll('&','&amp;').replaceAll('<','&lt;')
const script = js.replace(/<\/script/gi,'<\\/script').replaceAll('\r\n','\n')
const hash = createHash('sha256').update(script).digest('base64')
const header = `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'sha256-${hash}'; style-src 'unsafe-inline'; connect-src 'none'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Aegis · Trace Lab</title><style>${css}</style></head><body>
<main id="lab"></main><footer class="workspace-footer"><details><summary>Aegis · Apache-2.0 / Third-party notices</summary>
<pre style="white-space:pre-wrap;overflow-wrap:anywhere">${escape(notices)}</pre></details></footer>`
await mkdir('build', {recursive:true})
await writeFile('build/aegis-lab.html', header + '<script>' + script + '</script></body></html>')
await writeFile('build/aegis-compare.mjs', cli.js)
await writeFile('build/NOTICES.txt', notices)
console.log('Built build/aegis-lab.html, build/aegis-compare.mjs and build/NOTICES.txt')
