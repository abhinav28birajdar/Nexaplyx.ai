'use client'
import {useEffect,useRef,useState} from 'react'
import {applicationUpdates,type ApplicationUpdate} from '../application-updates'

export function ApplicationNotices({jobs,select}:{jobs:ApplicationUpdate[];select:(id:string)=>void}){
  const previous=useRef<Map<string,string> | undefined>(undefined)
  const [notices,setNotices]=useState<{id:string;message:string}[]>([])
  useEffect(()=>{
    const {next,updates}=applicationUpdates(previous.current,jobs)
    previous.current=next
    if(updates.length) setNotices(current=>{
      const byJob=new Map(current.map(item=>[item.id,item]))
      for(const update of updates) byJob.set(update.id,update)
      return [...byJob.values()].slice(-8)
    })
  },[jobs])
  return <aside aria-label="Application updates" aria-live="polite">
    {notices.map(item=><div className="feedback" key={item.id}>
      <span>{item.message}</span>{' '}
      <button onClick={()=>select(item.id)}>View application</button>{' '}
      <button onClick={()=>setNotices(current=>current.filter(n=>n.id!==item.id))}>Dismiss</button>
    </div>)}
  </aside>
}
