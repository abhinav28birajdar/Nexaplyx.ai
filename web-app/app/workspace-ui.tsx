'use client'
import Link from 'next/link'
import {useRouter} from 'next/navigation'
import {ApplicationNotices} from './application-notices'
import { useEffect, useState, type FormEvent } from 'react'
import { QueryClient, QueryClientProvider, useQuery, useQueryClient } from '@tanstack/react-query'
import { Channel, Realtime } from 'appwrite'
import { z } from 'zod'
import { create } from 'zustand'
import { Activity, BriefcaseBusiness, CircleHelp, Files, ListOrdered, Settings, UserRound } from 'lucide-react'
import { account, client, configured, gateway } from '../cloud-client'
import { RunPreview } from './run-preview'
import { GmailSettings } from './gmail-settings'
import { AccountPanel,type User } from './account-panel'
import { ProfileEditor,type Profile } from './profile-editor'

type Job={id:string;url:string;mode:string;state:string;updated:string;sent:boolean;detail:{form_progress?:{page:number;validated_fields:number;final_page:boolean};title?:string;company?:string;receipt?:string;question?:{id:string;title:string;kind:string;choices:string[]};coverage?:{percent:number};files?:Record<string,string>}}
type JobDetail=Job&{events:{message:string;at:string}[]}
type Workspace={can_pause?:boolean;extended_profile?:boolean;profile:Profile|null;jobs:Job[];worker_online:boolean;documents:{id:string;name:string;kind:string;job:string}[]}
const labels:Record<string,string>={dashboard:'Overview',new:'New application',profile:'Candidate profile',onboarding:'Onboarding',queue:'Job queue',tracker:'Application tracker',live:'Run details',documents:'Document manager',answers:'Employer questions',analytics:'Career analytics',notifications:'Activity',settings:'Account and permissions',help:'Help and diagnostics'}
const nav=[['dashboard',BriefcaseBusiness],['new',Activity],['profile',UserRound],['queue',ListOrdered],['documents',Files],['settings',Settings],['help',CircleHelp]] as const
const useSelection=create<{id:string;select:(id:string)=>void}>(set=>({id:'',select:id=>set({id})}))
const jobUrl=z.url({protocol:/^https$/})
const stateName=(s:string)=>s.replaceAll('_',' ')
const msg=(e:unknown)=>e instanceof Error?e.message:'The request failed.'

export function CloudWorkspace({section}:{section:string}){
  const [cache]=useState(()=>new QueryClient({defaultOptions:{queries:{retry:false,staleTime:3000}}}))
  return <QueryClientProvider client={cache}><WorkspaceScreen section={section}/></QueryClientProvider>
}
function WorkspaceScreen({section}:{section:string}){
  const [user,setUser]=useState<User|null>(null),[ready,setReady]=useState(!configured),[notice,setNotice]=useState(''),[busy,setBusy]=useState(false)
  const [jobDraft,setJobDraft]=useState('')
  useEffect(()=>{
    if(section!=='new' && section!=='dashboard') return
    const incoming=new URLSearchParams(location.hash.slice(1)).get('job')
    if(incoming && incoming.length<=3000 && jobUrl.safeParse(incoming).success){
      sessionStorage.setItem('nexaplyx-job-draft',incoming)
      history.replaceState(history.state,'',location.pathname+location.search)
    }
    setJobDraft(sessionStorage.getItem('nexaplyx-job-draft')||'')
  },[section])
  const router=useRouter()
  const cache=useQueryClient(), selected=useSelection(s=>s.id),select=useSelection(s=>s.select)
  async function refreshUser(){try{setUser(await account!.get())}catch{setUser(null)}finally{setReady(true)}}
  useEffect(()=>{if(account)void refreshUser()},[])
  const workspace=useQuery({queryKey:['workspace',user?.$id],enabled:Boolean(user?.emailVerification),queryFn:async():Promise<Workspace>=>(await gateway('workspace')).json(),refetchInterval:20000})
  const data=workspace.data
  const jobs=data?.jobs||[]
  const visible=section==='answers'?jobs.filter(j=>j.state==='needs_answer'):section==='queue'?jobs.filter(j=>!['cancelled','applied','prepared','researched'].includes(j.state)):jobs
  const active=visible.find(j=>j.id===selected)||visible[0]
  const detail=useQuery({queryKey:['job',user?.$id,active?.id],enabled:Boolean(active&&user),queryFn:async():Promise<JobDetail>=>(await gateway('jobs/'+active!.id)).json(),refetchInterval:15000})
  function invalidate(){void cache.invalidateQueries({queryKey:['workspace']});void cache.invalidateQueries({queryKey:['job']})}
  useEffect(()=>{
    if(!client||!user?.emailVerification) return
    const rt=new Realtime(client);let closed=false
    const db=process.env.NEXT_PUBLIC_APPWRITE_DATABASE_ID||'nexaplyx_ai'
    void rt.subscribe([Channel.tablesdb(db).table('job_queue').row(),Channel.tablesdb(db).table('application_events').row()],()=>{
      if(!closed){void cache.invalidateQueries({queryKey:['workspace']});void cache.invalidateQueries({queryKey:['job']})}
    }).then(s=>{if(closed)void s.unsubscribe()}).catch(()=>{/* Polling remains active when the connection is offline. */})
    return ()=>{closed=true;void rt.disconnect().catch(()=>{})}
  },[user?.$id,user?.emailVerification,cache])
  async function run(fn:()=>Promise<void>){setBusy(true);setNotice('');try{await fn();invalidate()}catch(e){setNotice(msg(e))}finally{setBusy(false)}}
  function start(e:FormEvent<HTMLFormElement>){e.preventDefault();const form=e.currentTarget, fields=new FormData(form);void run(async()=>{
    const url=jobUrl.safeParse(fields.get('url'));if(!url.success)throw Error('Enter a public HTTPS employer URL.')
    const j:Job=await (await gateway('jobs',{method:'POST',body:JSON.stringify({url:url.data,mode:fields.get('mode')})})).json()
    sessionStorage.removeItem('nexaplyx-job-draft');setJobDraft('');select(j.id);setNotice('Application in tracker · '+stateName(j.state));form.reset()
  })}
  function command(action:string){if(active)void run(async()=>{await gateway('jobs/'+active.id+'/action',{method:'POST',body:JSON.stringify({action})})})}
  function download(id:string,name:string){void run(async()=>{const blob=await (await gateway('documents/'+id)).blob(),href=URL.createObjectURL(blob);const a=document.createElement('a');a.href=href;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(href),30000)})}
  const authPage=['signin','signup','verify','reset','recover'].includes(section)
  const title=labels[section]||'Account access'
  return <div className="cloud-shell"><aside className="cloud-nav"><strong>Career workspace</strong><nav aria-label="Workspace">{nav.map(([k,Icon])=><Link key={k} href={'/workspace/'+k} aria-current={section===k?'page':undefined}><Icon size={16}/>{labels[k]}</Link>)}</nav></aside>
    <div className="cloud-main"><div className="workspace-head"><h1>{title}</h1>{data&&<span className="worker-status">{data.worker_online?'Worker online':'Worker offline'}</span>}</div>
    {data&&user?.emailVerification&&<ApplicationNotices key={user.$id} jobs={data.jobs} select={id=>{select(id);router.push('/workspace/tracker')}}/>}
    {section==='help'?<Help/>:!ready?<p role="status">Checking your session…</p>:authPage||!user?.emailVerification?<AccountPanel section={section} user={user} refresh={refreshUser}/>:<>
    {section==='settings'&&<><AccountPanel section={section} user={user} refresh={refreshUser}/><GmailSettings/></>}
    {workspace.error?<p className="feedback error" role="alert">{msg(workspace.error)} <button onClick={()=>workspace.refetch()}>Retry</button></p>:!data?<p role="status">Loading your workspace…</p>:<>
    {['profile','onboarding','settings'].includes(section)?<ProfileEditor extended={data.extended_profile} email={user.email} profile={data.profile} onSaved={invalidate}/>:<>
    {['dashboard','new'].includes(section)&&<section className="panel"><h2>Start an application</h2>{!data.profile?.verified||!data.profile.allow_cloud?<p><Link href="/workspace/profile">Verify your candidate profile and allow cloud processing</Link> before starting.</p>:null}
      <form onSubmit={start}><label>Job posting URL<input name="url" value={jobDraft} onChange={e=>setJobDraft(e.target.value)} type="url" required maxLength={3000} placeholder="https://careers.example.com/jobs/123"/></label><label>Application mode<select name="mode" defaultValue="review"><option value="review">Review before sending</option><option value="resume">Generate documents</option><option value="research">Research the role</option><option value="autonomous" disabled={!data.profile?.allow_submit}>Autonomous submission</option></select></label>
      <button disabled={busy||!data.profile?.verified||!data.profile?.allow_cloud}>Start Agent</button></form></section>}
    {section==='documents'?<section className="panel"><h2>Private documents</h2>{data.documents.length?data.documents.map(d=><div className="cloud-row" key={d.id}><span>{d.name}</span><button onClick={()=>download(d.id,d.name)}>Download</button></div>):<p>No documents yet. Import a résumé or prepare an application.</p>}</section>:
      section==='analytics'?<section className="panel"><h2>Application outcomes</h2>{Object.entries(jobs.reduce((out,j)=>({...out,[j.state]:(out[j.state]||0)+1}),{} as Record<string,number>)).map(([k,n])=><p key={k}>{stateName(k)} · {n}</p>)}{!jobs.length&&<p>Your first application will appear here.</p>}</section>:
      <section className="panel"><div className="workspace-head"><h2>{section==='answers'?'Awaiting your answer':'Applications'}</h2><span>{visible.length}</span></div>
      <nav className="cloud-tabs"><Link href="/workspace/tracker">All jobs</Link><Link href="/workspace/answers">Questions</Link><Link href="/workspace/analytics">Analytics</Link><Link href="/workspace/notifications">Activity</Link></nav>
      {visible.length===0?<p>No matching applications.</p>:<div className="cloud-split"><ul className="jobs">{visible.map(j=><li key={j.id}><button className="job" aria-pressed={active?.id===j.id} onClick={()=>select(j.id)}><strong>{j.detail.title||new URL(j.url).hostname}</strong><span>{stateName(j.state)}</span></button></li>)}</ul>
      {active&&<div className="run-detail"><h3>{active.detail.title||'Application details'}</h3><a href={active.url} target="_blank" rel="noreferrer">Open employer posting</a><p>{stateName(active.state)} · {active.mode}</p>
      {Object.entries(active.detail.files||{}).map(([name,id])=><button className="secondary" key={id} onClick={()=>download(id,name)}>{name}</button>)}
      {active.state==='running'&&<RunPreview key={active.id} job={active.id}/>}
      {active.detail.form_progress&&<p>Form page {active.detail.form_progress.page}{active.detail.form_progress.final_page?' (final page)':''} &middot; {active.detail.form_progress.validated_fields} distinct fields validated</p>}
      {active.detail.receipt&&<p>Employer reference <strong>{active.detail.receipt}</strong></p>}
      {active.state==='review'&&<button disabled={busy} onClick={()=>command('approve')}>Approve sending this application</button>}
      {data.can_pause&&['running','queued'].includes(active.state)&&!active.sent&&<button disabled={busy} onClick={()=>command('pause')}>Pause application</button>}
      {active.state==='paused'&&<button disabled={busy} onClick={()=>command('resume')}>Resume application</button>}
      {active.state==='blocked'&&!active.sent&&<button disabled={busy} onClick={()=>command('resume')}>Retry this application</button>}
      {active.state==='needs_answer'&&active.detail.question&&<form key={active.detail.question.id} onSubmit={e=>{e.preventDefault();const a=new FormData(e.currentTarget).get('answer');void run(async()=>{await gateway('jobs/'+active.id+'/answer',{method:'POST',body:JSON.stringify({prompt:active.detail.question!.id,answer:a})})})}}><label>{active.detail.question.title}{active.detail.question.choices.length?<select name="answer" required defaultValue=""><option value="">Choose an answer</option>{active.detail.question.choices.map(v=><option key={v}>{v}</option>)}</select>:<textarea name="answer" maxLength={2000} required/>}</label><button disabled={busy}>Answer and resume</button></form>}
      {!active.sent&&['queued','running','review','needs_answer','blocked','paused'].includes(active.state)&&<button className="secondary" disabled={busy} onClick={()=>command('cancel')}>Cancel run</button>}
      <h3>Execution history</h3>{detail.error?<p role="alert">{msg(detail.error)}</p>:<ol>{detail.data?.events.map((e,i)=><li key={i}><time>{new Date(e.at).toLocaleString()}</time> {e.message}</li>)}</ol>}</div>}</div>}</section>}
    </>}</>}</>}{notice&&<p className="feedback" role="status">{notice}</p>}</div></div>
}
function Help(){
  return <section className="panel"><h2>Cloud setup</h2><p>Appwrite browser configuration is {configured?'present':'missing'}. The gateway and worker need the same project and database.</p>
    <p>Verify your candidate profile, enable cloud processing, and paste an employer URL. Research and document modes never submit an application. Review mode asks for approval before sending.</p>
    <p>A saved receipt means the employer returned a unique confirmation. An uncertain result needs a check with the employer before any further attempt.</p>
    <Link href="/workspace/signin">Open account sign-in</Link></section>
}
