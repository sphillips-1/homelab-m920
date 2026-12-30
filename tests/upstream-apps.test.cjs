const test = require('node:test')
const assert = require('node:assert/strict')
const {plan, update} = require('../scripts/upstream-apps.cjs')
const image = 'example/server'
const digest = 'sha256:' + 'a'.repeat(64)
const source = '    image: example/server:1.4.9@' + digest + '\n    image: nginx:1\n'
const next = plan(source, image, {tag_name:'v1.4.12'})
test('updates only the intended pin using the index digest', () => {
  const manifest = 'Digest: ' + digest + '\n  Platform: linux/amd64\n'
  assert.equal(update(source, next, manifest), source.replace('1.4.9','1.4.12'))
  assert.throws(() => update(source, next, manifest.replace('amd64','arm64')))
  assert.throws(() => update(source, next, 'Platform: linux/amd64'))
})
test('supports Jellyfin tags and skips repeats and downgrades', () => {
  const pin = 'image: example/server:10.11.11'
  assert.equal(plan(pin, image, {tag_name:'v12.4'}).version, '12.4')
  assert.equal(plan('image: example/server:12.4', image, {tag_name:'12.4'}), null)
  assert.equal(plan(source, image, {tag_name:'1.4.8'}), null)
})
test('rejects ambiguous pins and unstable releases', () => {
  for (const input of ['', source + source, 'image: example/server:latest'])
    assert.throws(() => plan(input, image, {tag_name:'2.0.0'}))
  for (const release of [{tag_name:'2.0.0-rc1'}, {tag_name:'2.0.0', prerelease:true}, {tag_name:'2.0.0', draft:true}])
    assert.throws(() => plan(source, image, release))
})

const {payload} = require('../scripts/notify-app-update.cjs')
const event = {RESULT:'success', PR_URL:'https://github.com/example/home/pull/61',
  RELEASE_URL:'https://github.com/example/app/releases/tag/v2.0.0'}

test('Discord places both links before upstream Markdown for all apps', () => {
  for (const name of ['HolyArrs','Audiobookshelf','Jellyfin']) {
    const APP = name.toLowerCase()
    const notes = '### Changes\n@everyone\nPR_URL=untrusted'
    const body = payload({...event, APP, UPDATE:APP + ' 1.0.0 → 2.0.0', RELEASE_PREVIEW:JSON.stringify(notes)})
    assert.ok(body.content.includes(name + ' 1.0.0 → 2.0.0'))
    assert.ok(body.content.includes('Review and merge PR #61](<' + event.PR_URL + '>)'))
    assert.ok(body.content.includes('Full release notes](<' + event.RELEASE_URL + '>)'))
    assert.equal(body.embeds[0].description, notes)
    assert.deepEqual(body.allowed_mentions.parse, [])
  }
})

test('empty, long and unchanged releases', () => {
  const input = {...event, APP:'jellyfin', UPDATE:'jellyfin 1 → 2'}
  assert.deepEqual(payload(input).embeds, [])
  const long = payload({...input, RELEASE_PREVIEW:JSON.stringify('a'.repeat(5000))})
  assert.ok(long.embeds[0].description.length <= 4096)
  assert.match(long.embeds[0].description, /full release notes/)
  assert.equal(payload({...input, PR_URL:''}), null)
  assert.match(payload({...input, RESULT:'failure'}).content, /check failure/)
})

const {eligible} = require('../scripts/classify-app-deploy.cjs')
const {apps} = require('../scripts/upstream-apps.cjs')
for (const [app, [, image]] of Object.entries(apps)) {
  test('only an isolated owner-merged upgrade qualifies for ' + app, () => {
    const repo = 'owner/repo'
    const pr = {merge_commit_sha:'sha', merged_at:'today', base:{ref:'main'},
      head:{ref:'codex/upstream-' + app + '-2.0.0', repo:{full_name:repo}},
      user:{login:'github-actions[bot]'}, merged_by:{login:'owner'}}
    const file = 'services/' + app + '/compose.yml'
    const before = '    image: ' + image + ':1.0.0@' + digest + '\n'
    const after = before.replace('1.0.0', '2.0.0').replace(digest,'sha256:' + 'b'.repeat(64))
    const check = (metadata, source=before, target=after) =>
      eligible({...pr,...metadata}, repo, 'sha', file, source, target)
    assert.equal(check({}), app)
    assert.equal(check({merged_by:{login:'other'}}), '')
    assert.equal(check({user:{login:'owner'}}), '')
    assert.equal(check({merge_commit_sha:'other'}), '')
    assert.equal(check({}, before, after + '    privileged: true\n'), '')
    assert.equal(check({}, before.replace('1.0.0','3.0.0')), '')
    assert.equal(check({}, before, after.split('@')[0] + '\n'), '')
  })
}

test('deployment run link only on unsuccessful results', () => {
  const env = {VALIDATION:'success', DEPLOYMENT:'success', GITHUB_SERVER_URL:'https://github.com',
    GITHUB_REPOSITORY:'owner/repo', GITHUB_RUN_ID:'123'}
  const summary = () => 'Jellyfin'
  assert.equal(payload(env, summary).content, 'Jellyfin')
  assert.match(payload({...env, DEPLOYMENT:'failure'}, summary).content, /actions\/runs\/123/)
})

test('owner merges cover service, workflow and documentation changes', () => {
  const {approved} = require('../scripts/classify-app-deploy.cjs')
  const pr = {merge_commit_sha:'abc', merged_at:'today', base:{ref:'main'},
    head:{repo:{full_name:'owner/repo'}}, merged_by:{login:'owner'}}
  const check = (changes, paths=['README.md','services/codex-remote/compose.yml','.github/workflows/deploy.yml']) =>
    approved({...pr,...changes}, 'owner/repo', 'abc', paths)
  assert.equal(check({}), true)
  assert.equal(check({merged_at:null}), false)
  assert.equal(check({merged_by:{login:'other'}}), false)
  assert.equal(check({head:{repo:{full_name:'fork/repo'}}}), false)
  assert.equal(check({merge_commit_sha:'other'}), false)
  assert.equal(check({}, ['README.md','terraform/main.tf']), false)
  assert.equal(check({}, ['scripts/apply-authentik-blueprint.sh']), false)
})
