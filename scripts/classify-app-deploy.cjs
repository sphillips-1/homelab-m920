const {execFileSync} = require('node:child_process')
const fs = require('node:fs')
const {apps, plan} = require('./upstream-apps.cjs')

function eligible(pr, repo, sha, file, before, after) {
  if (pr.merge_commit_sha !== sha || !pr.merged_at || pr.base.ref !== 'main' ||
      pr.head.repo?.full_name !== repo || pr.user.login !== 'github-actions[bot]' ||
      pr.merged_by?.login !== repo.split('/')[0]) return ''
  for (const [app, [, image]] of Object.entries(apps)) {
    if (file !== 'services/' + app + '/compose.yml') continue
    const prefix = 'codex/upstream-' + app + '-'
    if (!pr.head.ref.startsWith(prefix)) return ''
    const version = pr.head.ref.slice(prefix.length)
    if (!/^\d+\.\d+(?:\.\d+)?$/.test(version)) return ''
    const change = plan(before, image, {tag_name:version})
    const digest = after.match(/@sha256:[a-f0-9]{64}/)?.[0]
    if (!change || !digest) return ''
    const expected = before.replace(/^([ \t]*image:[ \t]*)(\S+)/gm, (line, indent, pin) =>
      pin === change.pin ? indent + change.ref + digest : line)
    return expected === after && before !== after ? app : ''
  }
  return ''
}

function approved(pr, repo, sha, paths) {
  return pr.merge_commit_sha === sha && !!pr.merged_at && pr.base.ref === 'main' &&
    pr.head.repo?.full_name === repo && pr.merged_by?.login === repo.split('/')[0] &&
    paths.length > 0 && !paths.some(path => path.startsWith('terraform/') ||
      path === 'scripts/apply-authentik-blueprint.sh')
}

function classify() {
  const {GITHUB_REPOSITORY:repo, GITHUB_SHA:sha, BEFORE:base} = process.env
  const run = (...args) => execFileSync(args.shift(), args, {encoding:'utf8'})
  const api = path => JSON.parse(run('gh','api','repos/' + repo + '/' + path))
  if (run('git','rev-parse',sha + '^1').trim() !== base) return {}
  const paths = run('git','diff','--name-only','--no-renames','-z',base,sha).split('\0').filter(Boolean)
  const prs = api('commits/' + sha + '/pulls')
  if (prs.length !== 1) return {}
  const pr = api('pulls/' + prs[0].number)
  if (!approved(pr, repo, sha, paths)) return {}
  const prior = api('actions/workflows/deploy.yml/runs?branch=main&head_sha=' + base).workflow_runs
  if (prior[0]?.conclusion !== 'success') return {}
  const result = {merged:true}
  const raw = run('git','diff','--raw','--no-renames',base,sha).trim()
  const match = raw.match(/^:100644 100644 \w+ \w+ M\t(services\/[a-z]+\/compose\.yml)$/)
  if (match) {
    const file = match[1]
    result.app = eligible(pr, repo, sha, file,
      run('git','show',base + ':' + file), run('git','show',sha + ':' + file))
  }
  return result
}

if (require.main === module) {
  let decision = {}
  try { decision = classify() } catch {
    console.warn('::warning::Unable to confirm merge. Using infrastructure review.')
  }
  fs.appendFileSync(process.env.GITHUB_OUTPUT,
    'merged=' + !!decision.merged + '\napp=' + (decision.app || '') + '\n')
}
module.exports = {approved, eligible, classify}
