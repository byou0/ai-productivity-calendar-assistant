import { createRailwayContext, defineRailway, preserve, project, service } from 'railway/iac'

// Configure repository sources and sealed variables in Railway before applying.
// No databases, public domains, migrations, volumes or credentials are provisioned here.
export default defineRailway((ctx = createRailwayContext()) => {
  const build = { builder: 'DOCKERFILE' as const, dockerfilePath: 'Dockerfile' }
  const deploy = {
    numReplicas: 1,
    restartPolicyType: 'ON_FAILURE' as const,
    restartPolicyMaxRetries: 10,
    drainingSeconds: 60,
  }
  const common = { APP_ENV: 'production', POSTGRES_POOL_MAX_SIZE: '2' }
  const web = service('backend', {
    build,
    start: 'sh -c "exec uvicorn backend.railway_app:app --host 0.0.0.0 --port ${PORT:-8000} --timeout-graceful-shutdown 30"',
    deploy: { ...deploy, healthcheckPath: '/health/ready', healthcheckTimeout: 120 },
    env: { ...common, CHAT_CLEANUP_ENABLED: '0', NOTIFICATIONS_SCHEDULER_ENABLED: '0',
      DATABASE_URL: preserve(), SUPABASE_URL: preserve(),
      CORS_ALLOWED_ORIGINS: preserve(), OPENAI_API_KEY: preserve(), OPENAI_MODEL: preserve(),
      GOOGLE_TOKEN_ENCRYPTION_KEY: preserve(), GOOGLE_OAUTH_CLIENT_JSON: preserve(),
      GOOGLE_OAUTH_REDIRECT_URI: preserve(), GOOGLE_OAUTH_FRONTEND_RETURN_URL: preserve() },
  })
  const worker = service('background-worker', {
    build,
    start: 'python -m backend.background_worker',
    deploy: { ...deploy, healthcheckPath: null },
    env: { ...common, NOTIFICATION_POLL_INTERVAL_SECONDS: '60', DATABASE_URL: preserve(),
      NOTIFICATION_MAINTENANCE_DATABASE_URL: preserve(), CHAT_MAINTENANCE_DATABASE_URL: preserve(),
      GOOGLE_TOKEN_ENCRYPTION_KEY: preserve(), GOOGLE_OAUTH_CLIENT_JSON: preserve(),
      GOOGLE_OAUTH_REDIRECT_URI: preserve(), CORS_ALLOWED_ORIGINS: preserve() },
  })
  return project(ctx.projectName || 'dehaze', { resources: [web, worker] })
})
