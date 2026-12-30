const {execFileSync} = require('node:child_process')
const fs = require('node:fs')

const apps = {
  jellyfin: ['jellyfin/jellyfin', 'jellyfin/jellyfin'],
  audiobookshelf: ['advplyr/audiobookshelf', 'ghcr.io/advplyr/audiobookshelf'],
  holyarrs: ['HolyArrs/HolyArrs', 'holyarrs/holyarrs'],
}

function plan(source, image, release) {
  const tag = release.tag_name
  if (release.draft || release.prerelease || !/^v?\d+\.\d+(?:\.\d+)?$/.test(tag))
    throw Error('Unexpected stable release tag ' + tag)
  const version = tag.replace(/^v/, '')
  const lines = source.match(/^[ \t]*image:[ \t]*\S+/gm) || []
  const pins = lines.map(line => line.split(/\s+/).pop()).filter(pin => pin.startsWith(image + ':'))
  const current = pins[0]?.slice(image.length + 1).match(/^(\d+\.\d+(?:\.\d+)?)(?:@sha256:[a-f0-9]{64})?$/)
  if (pins.length !== 1 || !current) throw Error('Check Compose pin for ' + image)
  const old = current[1]
  if (version.localeCompare(old, 'en', {numeric:true}) <= 0) return null
  return {old, version, pin:pins[0], ref:image + ':' + version}
}

function update(source, candidate, manifest) {
  const digest = manifest.match(/^Digest:\s+(sha256:[a-f0-9]{64})\s*$/m)?.[1]
  if (!digest || !/Platform:\s+linux\/amd64\b/.test(manifest))
    throw Error('Missing index digest or linux/amd64 manifest')
  return source.replace(/^([ \t]*image:[ \t]*)(\S+)/gm, (line, prefix, pin) =>
    pin === candidate.pin ? prefix + candidate.ref + '@' + digest : line)
}

function check(app, run = (cmd, ...args) => execFileSync(cmd, args, {encoding:'utf8'}).trim()) {
  const [repo, image] = apps[app]
  const file = 'services/' + app + '/compose.yml'
  const source = fs.readFileSync(file, 'utf8')
  const release = JSON.parse(run('gh','api','repos/' + repo + '/releases/latest'))
  const candidate = plan(source, image, release)
  const report = msg => fs.appendFileSync(process.env.GITHUB_STEP_SUMMARY, app + ' — ' + msg + '\n\n')
  if (!candidate) return report('No newer stable release (' + release.tag_name + ')')
  const {old, version, ref} = candidate
  const branch = 'codex/upstream-' + app + '-' + version
  const existing = JSON.parse(run('gh','pr','list','--base','main','--head',branch,'--state','all','--json','url,state'))
  if (existing.length) return report(existing[0].state + ' ' + existing[0].url)
  fs.appendFileSync(process.env.GITHUB_ENV, 'UPDATE=' + app + ' ' + old + ' → ' + version + '\n')
  const manifest = run('docker','buildx','imagetools','inspect',ref)
  fs.writeFileSync(file, update(source, candidate, manifest))
  const title = 'Update ' + app + ' from ' + old + ' to ' + version
  if (run('git','ls-remote','--heads','origin','refs/heads/' + branch)) {
    // A previous run may have pushed successfully before PR creation failed.
    run('git','fetch','origin','refs/heads/' + branch)
    if (run('git','diff','--name-only','HEAD...FETCH_HEAD') !== file ||
        run('git','diff','--name-only','FETCH_HEAD','--',file))
      throw Error('Review existing branch ' + branch)
  } else {
    run('git','switch','-c',branch)
    run('git','-c','user.name=github-actions[bot]','-c','user.email=41898282+github-actions[bot]@users.noreply.github.com','commit','-m',title,'--',file)
    run('git','push','origin','HEAD:refs/heads/' + branch)
  }
  const notes = 'https://github.com/' + repo + '/releases/tag/' + release.tag_name
  const url = run('gh','pr','create','--base','main','--head',branch,'--title',title,'--body',
    'Release notes: ' + notes + '\n\nCheck migrations, integration compatibility and a restorable backup before merging. Merge triggers Deploy. Close superseded updates.')
  // JSON keeps multiline upstream Markdown in a single environment entry.
  const preview = JSON.stringify((release.body || '').trim().slice(0, 3501))
  fs.appendFileSync(process.env.GITHUB_ENV, 'RELEASE_URL=' + notes + '\nRELEASE_PREVIEW=' + preview + '\n')
  report(url)
  fs.appendFileSync(process.env.GITHUB_ENV, 'PR_URL=' + url + '\n')
}

module.exports = {apps, plan, update}
if (require.main === module) check(process.argv[2])
