export type Posting = { url: string; title: string; company: string; location: string; sections: string[]; importNotice?: string }

export function canonicalPosting(raw: string) {
  try {
    const url = new URL(raw.trim())
    if (url.protocol !== 'https:' || url.username || url.password || url.port
      || !['boards.greenhouse.io', 'job-boards.greenhouse.io'].includes(url.hostname)) return null
    const match = /^\/([a-z0-9_-]{1,120})\/jobs\/(\d{1,18})\/?$/i.exec(url.pathname)
    if (!match) return null
    const [, board, id] = match
    return { board, id, url: 'https://job-boards.greenhouse.io/' + board + '/jobs/' + id }
  } catch {
    return null
  }
}
