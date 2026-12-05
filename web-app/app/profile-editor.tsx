'use client'
import {useState} from 'react'
import {useForm} from 'react-hook-form'
import {gateway} from '../cloud-client'

export type Profile={name:string;email:string;facts:string[];application_fields:Record<string,string>;verified:boolean;allow_cloud:boolean;allow_upload:boolean;allow_submit:boolean;allow_model:boolean}
const fields:Record<string,string>={first_name:'First name',last_name:'Last name',phone:'Phone',city:'City',country:'Country',current_company:'Employer',current_title:'Job title',school:'University',degree:'Degree',field_of_study:'Field of study',linkedin:'LinkedIn',portfolio:'Portfolio',github:'GitHub'}
const preferences:Record<string,string>={notice_days:'Notice period in days',expected_salary:'Expected salary (include currency and period)',preferred_location:'Preferred location',preferred_role:'Preferred job title',work_authorization:'Work authorization',certifications:'Certifications'}
const flags={verified:'I verified these facts and contact details.',allow_cloud:'Allow cloud processing for my applications.',allow_upload:'Allow requested documents and profile fields to be sent to supported employers.',allow_submit:'Allow automatic submission on jobs I start in Autonomous mode.',allow_model:'Share public posting text with Gemini for job analysis.'}

export function ProfileEditor({profile,email,onSaved,extended=false}:{extended?:boolean;profile:Profile|null;email:string;onSaved:()=>void}){
  type Fields=Omit<Profile,'facts'>&{facts:string}
  const form=useForm<Fields>({defaultValues:{name:'',email,application_fields:{},verified:false,allow_cloud:false,allow_submit:false,allow_upload:false,allow_model:false,...profile,facts:profile?.facts.join('\n')||''}})
  const [notice,setNotice]=useState(''),[importing,setImporting]=useState(false)
  async function upload(file:File){
    setImporting(true)
    try {
      const body=new FormData();body.set('file',file)
      const result=await (await gateway('documents/import',{method:'POST',body})).json()
      const existing=form.getValues('facts')
      form.setValue('facts',[existing,...result.draft_facts].filter(Boolean).join('\n'))
      form.setValue('verified',false);setNotice('Original saved privately. Review the extracted lines, then verify your profile.')
    }catch(e){setNotice(e instanceof Error?e.message:'Import failed.')}finally{setImporting(false)}
  }
  const save=form.handleSubmit(async data=>{
    try {
      const facts=data.facts.split('\n').map(x=>x.trim()).filter(Boolean)
      if(!facts.length||facts.length>100||facts.some(x=>x.length>500)) throw Error('Use 1–100 facts, one per line, up to 500 characters each.')
      await gateway('profile',{method:'PUT',body:JSON.stringify({...data,facts})});onSaved();setNotice('Profile version saved.')
    }catch(e){setNotice(e instanceof Error?e.message:'Could not save your profile.')}
  })
  const sharedContact = profile?.verified && profile.allow_upload
    ? JSON.stringify({...Object.fromEntries(Object.entries(profile.application_fields||{}).filter(([key])=>key in fields)),name:profile.name,email:profile.email})
    : undefined
  return <section className="panel" data-nexaplyx-contact={sharedContact}><h2>Candidate profile</h2><p>Only verified facts are used in applications. Saving a new version also updates your automation permissions.</p>
    <label>Import a résumé to private storage<input type="file" accept=".pdf,.docx,.txt" disabled={importing} onChange={e=>{const f=e.target.files?.[0];if(f)void upload(f);e.target.value=''}}/></label>
    <form onSubmit={save}><div className="field-grid"><label>Full name<input {...form.register('name')} required maxLength={160}/></label>
    <label>Application email<input {...form.register('email')} type="email" required maxLength={254}/></label></div>
    <label>Experience, education and skills · one fact per line<textarea rows={7} {...form.register('facts')} required/></label>
    <details><summary>Additional contact, education and work details</summary><div className="field-grid">{Object.entries(extended?{...fields,...preferences}:fields).map(([k,label])=><label key={k}>{label}<input {...form.register(('application_fields.'+k) as `application_fields.${string}`)} maxLength={300}/></label>)}</div></details>
    <fieldset><legend>Verification and permissions</legend>{Object.entries(flags).map(([k,label])=><label className="check" key={k}><input type="checkbox" {...form.register(k as keyof typeof flags)}/>{label}</label>)}</fieldset>
    <button disabled={form.formState.isSubmitting||importing}>Save profile and permissions</button><p role="status">{notice}</p></form></section>
}
