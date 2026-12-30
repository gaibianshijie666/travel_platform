// 将随前端打包的第三方组件名称和许可原文保留在交付物里。
import { readFile, writeFile, readdir } from 'node:fs/promises'
const root = new URL('../frontend/',import.meta.url)
const lock = JSON.parse(await readFile(new URL('package-lock.json',root),'utf8'))
const output=[]
for(const [path,info] of Object.entries(lock.packages)){
  if (!path||info.dev)continue
  const base = new URL(path+'/',root)
  const dir = await readdir(base)
  const titles = dir.filter(n=>/^(license|notice|copying)(\.(md|txt|rst))?$/i.test(n))
  const name=path.split('node_modules/').at(-1)
  output.push('==== '+name+' '+info.version+' ('+(info.license||'see upstream')+') ====','https://www.npmjs.com/package/'+name+'\n')
  for (const title of titles) output.push((await readFile(new URL(title,base),'utf8')).trim()+'\n')
  if(!titles.length) console.log('No separate license file:',name)
}
await writeFile(new URL('../docs/third-party-notices.txt',import.meta.url),output.join('\n'),'utf8')
