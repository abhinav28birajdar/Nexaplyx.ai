import test from 'node:test'
import assert from 'node:assert/strict'
import {applicationUpdates} from '../application-updates.ts'

test('announces a verified receipt once after loading the initial workspace',()=>{
  const job={id:'a',state:'queued',detail:{title:'Engineer'}}
  const first=applicationUpdates(undefined,[job])
  assert.deepEqual(first.updates,[])
  const applied={...job,state:'applied',detail:{title:'Engineer',receipt:'APP-1123'}}
  const changed=applicationUpdates(first.next,[applied])
  assert.match(changed.updates[0].message,/confirmed receipt/)
  assert.deepEqual(applicationUpdates(changed.next,[applied]).updates,[])
  assert.deepEqual(applicationUpdates(first.next,[{...job,state:'applied'}]).updates,[])
})
