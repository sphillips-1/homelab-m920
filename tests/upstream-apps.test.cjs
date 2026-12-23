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
