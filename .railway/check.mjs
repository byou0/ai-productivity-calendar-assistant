// Offline SDK evaluation only: no Railway client, tokens, plan or apply calls.
import assert from 'node:assert/strict'
import definition from './railway.ts'
import { createRailwayContext } from 'railway/iac'

const result = await definition(createRailwayContext({ projectName: 'synthetic', environment: 'production' }))
assert.equal(result.resources.length, 2)
const [web, worker] = result.resources
assert.equal(web.name, 'backend')
assert.equal(worker.name, 'background-worker')
assert.equal(web.build.builder, 'DOCKERFILE')
assert.equal(worker.build.dockerfilePath, 'Dockerfile')
assert.equal(web.source, undefined) // Repository selection is an explicit operator step.
assert.equal(worker.source, undefined)
assert.equal(web.deploy.healthcheckPath, '/health/ready')
assert.equal(worker.deploy.healthcheckPath, undefined)
assert.match(web.deploy.startCommand, /backend\.railway_app:app/)
assert.equal(worker.deploy.startCommand, 'python -m backend.background_worker')
assert.deepEqual(worker.variables.NOTIFICATION_POLL_INTERVAL_SECONDS, { type: 'literal', value: '60' })
assert.ok(!('NOTIFICATION_POLL_INTERVAL_SECONDS' in web.variables))
assert.equal(web.deploy.numReplicas, 1)
assert.equal(worker.deploy.numReplicas, 1)
assert.equal(web.deploy.preDeployCommand, undefined)
assert.equal(worker.deploy.preDeployCommand, undefined)
assert.ok(!('CHAT_MAINTENANCE_DATABASE_URL' in web.variables))
assert.ok(!('NOTIFICATION_MAINTENANCE_DATABASE_URL' in web.variables))
assert.ok(!('MIGRATION_DATABASE_URL' in worker.variables))
assert.ok(!('OPENAI_API_KEY' in worker.variables))
console.log('Railway SDK offline configuration checks passed: two services, correct commands, no migrations or API maintenance credentials.')
