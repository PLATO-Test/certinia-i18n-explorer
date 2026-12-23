/** The run the band shows (hooks/progress.tsx). `agent` is the agent that called start_run; `before` is the run that
 * was going on when it did: the server ends that one only when it accepts the new arguments. */
export type Run = {
  agent?: string
  startedAt: number
  usecase: string
  lang: string
  phase: 'start' | 'pass1' | 'switch' | 'failed' | 'pass2'
  doing: string
  screens: number
  expected: number
  problems: number
  before: Run | null
}

declare module 'claude-code' {
  interface PluginState {
    'certinia-i18n-explorer': { run: Run | null; now: number }
  }
}
