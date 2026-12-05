const workspace = 'https://nexaplyx-ai.vercel.app'
const byId = id => document.getElementById(id)
const status = message => { byId('status').textContent = message }
async function start() {
  const [tab] = await chrome.tabs.query({active:true,currentWindow:true})
  const url = new URL(tab.url)
  if (url.protocol !== 'https:') throw Error('Open an HTTPS employer page or the NEXAPLYX profile page.')
  byId('host').textContent = url.hostname
  const saved = (await chrome.storage.session.get('profile')).profile || {}
  byId('name').value = saved.name || ''
  byId('email').value = saved.email || ''
  const run = handler => async event => {
    event.preventDefault()
    try { await handler() } catch (error) { status(error.message) }
  }
  byId('profile').onsubmit = run(async () => {
    await chrome.storage.session.set({profile:{name:byId('name').value.trim(),email:byId('email').value.trim()}})
    status('Contact details saved for this browser session.')
  })
  byId('clear').onclick = run(async () => {
    await chrome.storage.session.remove('profile')
    byId('profile').reset()
    status('Saved details cleared.')
  })
  const internal = url.origin === workspace
  for (const id of ['fill','queue','apply','attach']) byId(id).disabled=internal
  byId('import').hidden = !(internal && url.pathname === '/workspace/profile')
  byId('import').onclick = run(async () => {
    const [result] = await chrome.scripting.executeScript({target:{tabId:tab.id},func:() => {
      if (location.origin !== 'https://nexaplyx-ai.vercel.app' || location.pathname !== '/workspace/profile') return null
      const payload = document.querySelector('[data-nexaplyx-contact]')?.dataset.nexaplyxContact
      return payload ? JSON.parse(payload) : null
    }})
    if (!result.result) throw Error('Save a verified profile with employer sharing enabled first.')
    await chrome.storage.session.set({profile:result.result})
    byId('name').value=result.result.name
    byId('email').value=result.result.email
    status('Saved workspace contact details imported for this browser session.')
  })
  byId('fill').onclick = run(async () => {
    const {profile} = await chrome.storage.session.get('profile')
    if (!profile) throw Error('Save or import contact details first.')
    const [result] = await chrome.scripting.executeScript({target:{tabId:tab.id},func:fillContactFields,args:[profile,url.href]})
    status(result.result || 'Page changed. Review the employer page.')
  })
  byId('queue').onclick = run(async () => {
    const target=new URL('/workspace/new',workspace)
    target.hash=new URLSearchParams({job:url.href}).toString()
    await chrome.tabs.create({url:target.href})
  })
  byId('apply').onclick = run(async () => {
    const [found]=await chrome.scripting.executeScript({target:{tabId:tab.id},func:findApplicationLink,args:[url.href]})
    if(!found.result || new URL(found.result).origin!==url.origin) throw Error('Open the application form directly on the employer page.')
    await chrome.tabs.update(tab.id,{url:found.result})
    window.close()
  })
  byId('attach').onclick = run(async () => {
    const file=byId('pdf').files[0]
    if(!file || file.size>4000000 || (await file.slice(0,5).text())!=='%PDF-') throw Error('Choose a PDF up to 4 MB.')
    const bytes=new Uint8Array(await file.arrayBuffer())
    let binary=''
    for(let pos=0;pos<bytes.length;pos+=8192) binary+=String.fromCharCode(...bytes.subarray(pos,pos+8192))
    const [result]=await chrome.scripting.executeScript({target:{tabId:tab.id},func:attachApplicationPdf,
      args:[url.href,byId('kind').value,file.name,btoa(binary)]})
    status(result.result || 'Review the upload on the employer page.')
  })
}
start().catch(error=>status(error.message))
