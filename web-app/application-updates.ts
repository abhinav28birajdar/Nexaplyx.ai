export type ApplicationUpdate = {
  id: string
  state: string
  detail: {title?: string; receipt?: string}
}

const messages: Record<string,string> = {
  review: 'Documents are ready for your review.',
  needs_answer: 'The employer needs an answer from you.',
  uncertain: 'Check the employer portal before retrying. Receipt is uncertain.',
  blocked: 'The application needs your attention.',
  researched: 'Job research is complete.',
  prepared: 'Your application documents are ready.',
  cancelled: 'Application cancelled.',
}

export function applicationUpdates(previous: Map<string,string> | undefined, jobs: ApplicationUpdate[]) {
  const next = new Map(jobs.map(job => [job.id,job.state]))
  const updates: {id:string; message:string}[] = []
  if (previous) {
    for (const job of jobs) {
      if (previous.get(job.id) === job.state) continue
      const message = job.state === 'applied' && job.detail.receipt
        ? 'The employer confirmed receipt of your application.'
        : messages[job.state]
      if (message) updates.push({id:job.id,message:(job.detail.title || 'Application')+' — '+message})
    }
  }
  return {next,updates}
}
