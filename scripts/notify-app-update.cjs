const {execFileSync} = require('node:child_process')
const env = process.env

function message(env = process.env) {
  if (env.APP) {
    if (env.RESULT !== 'success') return (env.UPDATE || env.APP) + ' update check ' + env.RESULT
    if (env.PR_URL) return env.UPDATE + ' ready for review ' + env.PR_URL
    return ''
  }
  const changes = []
  for (const app of ['jellyfin', 'audiobookshelf', 'holyarrs']) {
    const diff = execFileSync('git', ['diff', env.BEFORE, 'HEAD', '--', 'services/' + app + '/compose.yml'], {encoding:'utf8'})
    for (const match of diff.matchAll(/^\+ +image: ((?:ghcr.io\/advplyr\/audiobookshelf|holyarrs\/holyarrs|jellyfin\/jellyfin):[\d.]+)/gm))
      changes.push(match[1])
  }
  if (!changes.length) return ''
  return changes.join(', ') + ' — validation ' + env.VALIDATION + ', deployment ' + env.DEPLOYMENT
}

const names = {jellyfin:'Jellyfin', audiobookshelf:'Audiobookshelf', holyarrs:'HolyArrs'}

function payload(env, summarize = message) {
  const allowed_mentions = {parse:[]}
  if (env.APP && env.RESULT === 'success' && env.PR_URL && env.RELEASE_URL) {
    const title = env.UPDATE.replace(/^\S+/, names[env.APP])
    const number = env.PR_URL.split('/').pop()
    const content = '**' + title + '**\n[Review and merge PR #' + number + '](<' + env.PR_URL +
      '>)  •  [Full release notes](<' + env.RELEASE_URL + '>)'
    let notes = JSON.parse(env.RELEASE_PREVIEW || '""')
    if (notes.length > 3500) {
      const end = notes.lastIndexOf('\n', 3500)
      notes = notes.slice(0, end > 1750 ? end : 3500).replace(/[\uD800-\uDBFF]$/, '') + '\n… See full release notes above.'
    }
    const embeds = notes ? [{title:'Release notes', url:env.RELEASE_URL, description:notes}] : []
    return {content, embeds, allowed_mentions}
  }
  const summary = summarize(env)
  if (!summary) return null
  if (!env.APP && env.VALIDATION === 'success' && env.DEPLOYMENT === 'success') return {content:summary, allowed_mentions}
  const content = summary + '\n' + env.GITHUB_SERVER_URL + '/' + env.GITHUB_REPOSITORY + '/actions/runs/' + env.GITHUB_RUN_ID
  return {content, allowed_mentions}
}

async function notify() {
  if (!env.WEBHOOK) return
  const body = payload(env)
  if (!body) return
  const result = await fetch(env.WEBHOOK, {
    method:'POST', redirect:'error', signal:AbortSignal.timeout(15000),
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify(body)
  })
  if (!result.ok) throw Error('Discord rejected notification')
}

if (require.main === module) notify().catch(() => {
  console.error('::error::Could not send Discord app update. Check the webhook and run history.')
  process.exitCode = 1
})
module.exports = message
module.exports.payload = payload
