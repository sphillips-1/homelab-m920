const {execFileSync} = require('node:child_process')
const env = process.env

function message() {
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

async function notify() {
  if (!env.WEBHOOK) return
  const summary = message()
  if (!summary) return
  const content = summary + '\n' + env.GITHUB_SERVER_URL + '/' + env.GITHUB_REPOSITORY + '/actions/runs/' + env.GITHUB_RUN_ID
  const result = await fetch(env.WEBHOOK, {
    method:'POST', redirect:'error', signal:AbortSignal.timeout(15000),
    headers:{'Content-Type':'application/json'},
    body:JSON.stringify({content, allowed_mentions:{parse:[]}})
  })
  if (!result.ok) throw Error('Discord rejected notification')
}

if (require.main === module) notify().catch(() => {
  console.error('::error::Could not send Discord app update. Check the webhook and run history.')
  process.exitCode = 1
})
module.exports = message
