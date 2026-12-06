import { assertWorkspace, workspaceScope } from '../auth/workspace.js'

// Capture the identity once; delayed image reads must never write into a new account.
export function screenshotSession(storage) {
  const scope = workspaceScope()
  const key = `${scope.namespace}dehaze-screenshot-drafts-v1`
  return {
    assertActive: () => assertWorkspace(scope),
    read(suffix = '') {
      assertWorkspace(scope)
      try { return JSON.parse((storage ?? globalThis.sessionStorage).getItem(key + suffix) || 'null') } catch { return null }
    },
    write(value, suffix = '') {
      assertWorkspace(scope)
      const target = storage ?? globalThis.sessionStorage
      target.setItem(key + suffix, JSON.stringify(value))
    },
  }
}
