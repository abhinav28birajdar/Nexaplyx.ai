// Runs in Chrome's isolated world, only after a user selects the current tab.
function fillContactFields(profile, expectedUrl) {
  if (location.href !== expectedUrl) throw Error('The page changed. Reopen the assistant.')
  const visible = el => el.checkVisibility({checkOpacity:true, checkVisibilityCSS:true})
  if ([...document.querySelectorAll('input[type=password],input[autocomplete=one-time-code],iframe[src*="captcha" i]')].some(visible)) {
    return 'Complete authentication or verification on this page first.'
  }
  const names = new Map(Object.entries({
    'full name':'name','applicant name':'name','first name':'first_name','given name':'first_name',
    'last name':'last_name','surname':'last_name','family name':'last_name','email':'email',
    'email address':'email','application email':'email','phone':'phone','phone number':'phone',
    'city':'city','country':'country','linkedin url':'linkedin','github url':'github',
    'portfolio url':'portfolio','current employer':'current_company','current job title':'current_title'
  }))
  let count = 0
  for (const field of document.querySelectorAll('input')) {
    if (!['text','email','tel','url'].includes(field.type) || field.matches(':disabled,[readonly]') ||
        field.value || !visible(field) || field.closest('[inert],[aria-hidden=true]')) continue
    const group = field.closest('fieldset')?.querySelector('legend')?.textContent || ''
    const question = field.closest('[role=listitem]')
    const headings = question?.querySelectorAll('[role=heading],h2,h3')
    const questionLabel = headings?.length === 1 ? headings[0].textContent : ''
    const label = field.getAttribute('aria-labelledby')?.split(/\s+/).map(id=>document.getElementById(id)?.textContent || '').join(' ') ||
      field.getAttribute('aria-label') || [...field.labels].map(el=>el.textContent).join(' ') || questionLabel
    if (/referee|reference|emergency|supervisor|manager|recruiter|other person/i.test([group,label,field.name].join(' '))) continue
    const key = names.get(label.toLowerCase().replace(/\*/g,'').trim().replace(/\s+/g,' '))
    const value = profile[key]
    if (!value || (field.maxLength >= 0 && value.length > field.maxLength)) continue
    const probe = field.cloneNode(false)
    probe.value = value
    if (!probe.checkValidity()) continue
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(field,value)
    field.dispatchEvent(new Event('input',{bubbles:true}))
    field.dispatchEvent(new Event('change',{bubbles:true}))
    if (field.value === value) count++
  }
  return count+' field(s) filled. Review your answers and continue on the employer page.'
}

function attachApplicationPdf(expectedUrl, kind, filename, encoded) {
  if (location.href !== expectedUrl) throw Error('The page changed. Reopen the assistant.')
  const labelPattern = kind==='resume' ? /^(?:upload )?(?:your )?(?:resume|résumé|cv)(?: pdf)?$/i :
    /^(?:upload )?(?:your )?cover letter(?: pdf)?$/i
  const fields = [...document.querySelectorAll('input[type=file]')].filter(el => {
    const label=el.getAttribute('aria-label') || [...el.labels].map(l=>l.textContent).join(' ')
    const accept=el.accept.toLowerCase().split(',').map(x=>x.trim())
    return labelPattern.test(label.replace(/\*/g,'').trim()) && !el.matches(':disabled') &&
      el.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}) && !el.files.length &&
      accept.some(x=>['','.pdf','application/pdf','application/*','*/*'].includes(x))
  })
  if(fields.length!==1) return 'Select the upload field directly on this page.'
  const bytes=Uint8Array.from(atob(encoded),c=>c.charCodeAt(0))
  const transfer=new DataTransfer()
  transfer.items.add(new File([bytes],filename,{type:'application/pdf'}))
  fields[0].files=transfer.files
  fields[0].dispatchEvent(new Event('input',{bubbles:true}))
  fields[0].dispatchEvent(new Event('change',{bubbles:true}))
  return fields[0].files[0]?.name===filename ? 'PDF attached. Review the employer page.' : 'Check the upload on the employer page.'
}

function findApplicationLink(expectedUrl) {
  if(location.href!==expectedUrl) return null
  const links=[...document.querySelectorAll('a[href]')].filter(el=>
    /^(apply|apply now|apply for this job|apply for this position)$/i.test((el.getAttribute('aria-label')||el.innerText).trim()) &&
    el.checkVisibility({checkOpacity:true,checkVisibilityCSS:true}) && el.origin===location.origin &&
    el.protocol==='https:' && !el.username && !el.password)
  const targets=new Set(links.map(link=>link.href))
  return targets.size===1 ? [...targets][0] : null
}
