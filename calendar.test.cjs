const test = require('node:test')
const assert = require('node:assert/strict')
const vm = require('node:vm')
const source = require('node:fs').readFileSync(__dirname+'/app.js','utf8')
const el = {}
const context = {
 document:{querySelector:()=>el,getElementById:()=>el,addEventListener:()=>{}},
 location:{search:'?date=2026-12-24'}, window:{}, URLSearchParams
}
vm.runInNewContext(source.split('async function boot')[0],context)
const rows = [
 {start:'08:00',end:'09:13'},
 {start:'10:00',end:'11:00'},
 {start:'12:00',end:'12:30'}
]
test('start and end snap to five minutes without crossing neighbors',()=>{
 const move=(edge,target)=>context.resizeTime(rows,1,edge,target)
 assert.equal(move('start',577),'09:30')
 assert.equal(move('end',678),'11:15')
 assert.equal(move('start',510),'09:13')
 assert.equal(move('end',740),'12:00')
 assert.equal(move('start',680),'10:45')
 assert.equal(move('end',550),'10:15')
})
test('day expands outside the default window',()=>{
 assert.deepEqual([...context.bounds(rows)],[360,1380])
 assert.deepEqual([...context.bounds([{start:'03:32',end:'23:15'}])],[180,1440])
})
test('source summaries keep estimates separate from notes',()=>{
 assert.equal(context.source({evidence:'Codex and Slack; estimated'}),'Slack + Codex · est.')
 assert.equal(context.source({evidence:'User confirmation'}),'User confirmation')
})
