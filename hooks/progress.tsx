// The band above the prompt: line 1 is the whole run, line 2 what is happening now. It only watches the agent's calls of the
// plugin's own tools: it changes no call and no result, and a run goes on without it when it fails.
// The words of the server's results it reads (RESULTS) and the tools it names (DOING) are checked against
// texts/tools.yaml and the server's tools in tests/test_plugin_config.py.
import { atom, read, update } from 'claude-code'
import type { Register } from 'claude-code'
import type { Run } from '../types'

const run = atom({ plugin: 'certinia-i18n-explorer', key: 'run' } as const, null)
const now = atom({ plugin: 'certinia-i18n-explorer', key: 'now' } as const, 0)
const TOOL = /^mcp__plugin_certinia-i18n-explorer_explorer__/
const USUAL = 'a run usually takes 4-10 min'

// A refused call is not an MCP error, so only the text of a result says that something was done.
const RESULTS = {
  run_started: /^run started/,
  run_not_started: /^error: [\s\S]*\nUsage: /, // the run before it goes on
  no_run: /^error: no run in progress/,
  pass_2_started: /^pass 2 of \d+ · language (\S+)/,
  checkpoint_saved: /^checkpoint \S+ saved · pass (\d)/,
  recorded: /^recorded \(finding \d+\)/,
  finish_result: /^run finished/,
}

const DOING: Record<string, string> = {
  navigate: 'Opening a page',
  read_page: 'Reading the page',
  screenshot: 'Taking a screenshot',
  click: 'Clicking',
  fill: 'Filling in a field',
  select: 'Choosing a value',
  press: 'Pressing a key',
  inspect: 'Checking the layout',
  page_info: 'Checking the page language',
  checkpoint: 'Saving the screen',
  report_finding: 'Writing down a problem',
  finish: 'Writing the report',
}

const option = (args: string, name: string) => new RegExp(`--${name}[\\s=]+["']?([^\\s"']+)`).exec(args)?.[1] ?? ''

const clock = (ms: number) => {
  const s = Math.max(0, Math.floor(ms / 1000))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

// While a run starts, every other call is still one of the run before it.
const called = (r: Run, tool: string): Run => {
  if (r.phase === 'start') return { ...r, before: r.before && called(r.before, tool) }
  if (tool === 'next_pass' && r.phase !== 'pass2') return { ...r, phase: 'switch' }
  return { ...r, doing: DOING[tool] ?? r.doing }
}

const answered = (r: Run, tool: string, text: string, agent: string | undefined): Run | null => {
  if (r.phase === 'start' && (tool !== 'start_run' || r.agent !== agent)) {
    return { ...r, before: r.before && answered(r.before, tool, text, agent) }
  }
  if (tool === 'start_run') {
    if (r.phase !== 'start') return r // its agent was stopped before the answer came
    if (RESULTS.run_started.test(text)) return { ...r, phase: 'pass1', doing: 'Reading the page', before: null }
    return RESULTS.run_not_started.test(text) ? r.before : null
  }
  if (RESULTS.finish_result.test(text) || RESULTS.no_run.test(text)) return null
  const lang = RESULTS.pass_2_started.exec(text)?.[1]
  if (lang) return { ...r, phase: 'pass2', lang, doing: 'Reading the page', expected: r.screens, screens: 0 }
  // the server may be in either pass then; the next checkpoint says in which
  if (tool === 'next_pass' && r.phase === 'switch') return { ...r, phase: 'failed', doing: '' }
  const pass = RESULTS.checkpoint_saved.exec(text)?.[1]
  if (pass && r.phase === 'failed') {
    return pass === '2' ? { ...r, phase: 'pass2', expected: r.screens, screens: 1 } : { ...r, phase: 'pass1', screens: r.screens + 1 }
  }
  if (pass) return { ...r, screens: r.screens + 1 }
  if (RESULTS.recorded.test(text)) return { ...r, problems: r.problems + 1 }
  return r
}

const ended = (r: Run | null, agent: string | undefined): Run | null =>
  r && (r.agent === agent ? ended(r.before, agent) : { ...r, before: ended(r.before, agent) })

const line = (...parts: string[]) => parts.filter(Boolean).join(' · ')

const stage = (r: Run) => {
  if (r.phase === 'start') return `Preparing Salesforce: signing in${r.lang ? ' and emptying the week, up to 3 min' : ''}`
  const problems = `Problems: ${r.problems}`
  if (!r.lang) return line('One pass', r.doing, problems)
  if (r.phase === 'switch') return `Switching to ${r.lang}: emptying the week again, up to 40 s`
  if (r.phase === 'failed') return line(`Switching to ${r.lang} failed`, r.doing, problems)
  if (r.phase === 'pass1') return line('Pass 1 of 2: English', r.doing, `Screens saved: ${r.screens}`)
  return line(`Pass 2 of 2: ${r.lang}`, r.doing, `Screen ${r.screens}${r.expected ? ` of about ${r.expected}` : ''}`, problems)
}

export const register: Register = on => {
  let timer: { cancel: () => void } | undefined
  const stop = () => {
    timer?.cancel()
    timer = undefined
  }

  // When this fails, Claude Code goes on without it: a call that already went through keeps its result and is not sent again.
  on('tool.call', { tool: TOOL }, async ($, e, next) => {
    const tool = String(e.tool).replace(TOOL, '')
    if (tool === 'start_run') {
      const args = String((e as { arguments?: unknown }).arguments ?? '')
      const startedAt = await $.clock.now()
      const first: Run = { agent: e.agentId, startedAt, usecase: option(args, 'usecase'), lang: option(args, 'lang'),
        phase: 'start', doing: '', screens: 0, expected: 0, problems: 0, before: null }
      await update($, now, () => startedAt)
      await update($, run, r => ({ ...first, before: r }))
      stop()
      timer = $.clock.every(1000, async () => {
        const t = await $.clock.now()
        await update($, now, () => t)
      })
    } else {
      await update($, run, r => r && called(r, tool))
    }
    const result = await next(e)
    await update($, run, r => r && answered(r, tool, result.text ?? '', e.agentId))
    if ((await read($, run)) === null) stop()
    return result
  })

  // the agent stopped, by itself or by the person, without `finish`
  on('turn.complete', async ($, e, next) => {
    await update($, run, r => ended(r, e.agentId))
    if ((await read($, run)) === null) stop()
    return next(e)
  })

  on('ui.render', { component: 'AbovePrompt' }, async ($, e, next) => {
    const r = await read($, run)
    if (!r || e.props.hasSurvey) return next(e)
    const { Box, Text } = $.ui.resolve(e)
    const time = clock((await read($, now)) - r.startedAt)
    return (
      <Box flexDirection="column">
        <Text><Text bold>{r.usecase || 'i18n run'}</Text> · Running for {time}, {USUAL}</Text>
        <Text dimColor>{stage(r)}</Text>
      </Box>
    )
  })
}
