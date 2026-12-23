// The band of hooks/progress.tsx: `claude plugin test .` runs these with scripted calls (no server, no model).
import { expect, mock, test } from 'claude-code/testing'

const BAND = { plugin: 'certinia-i18n-explorer', component: 'AbovePrompt', surface: 'terminal',
  props: { hasSurvey: false, isCollapsed: false, isWorking: true, maxRows: 10, bodyColumns: 120 } } as const
const START = '--usecase UC-01 --lang fr:fr_CA'
const STARTED = 'run started · base URL https://x.example\nBudget: 200 tool calls'
const PASS_2 = 'pass 2 of 2 · language fr:fr_CA (the target language) · cleanup of the week'
const run = (time: string, usecase = 'UC-01') => `${usecase} · Running for ${time}, a run usually takes 4-10 min`

/** `say` runs one call of the agent `a1`, the server answering `text`; `lines` reads the band. */
const setup = ($: any, on: any) => {
  let answer: string | (() => Promise<string>) = ''
  const clock = mock.clock(on)
  const calls: any[] = [] // what reached the server
  on('tool.call', async (_: unknown, e: object) => {
    calls.push(e)
    const text = typeof answer === 'string' ? answer : await answer()
    return { result: { content: [{ type: 'text', text }] }, text }
  })
  on('turn.complete', (_: unknown, e: { answer: string }) => ({ text: e.answer }))
  const say = (tool: string, text: string | (() => Promise<string>), input: object = {}, agentId = 'a1') => {
    answer = text
    return $.tool.call({ tool: `mcp__plugin_certinia-i18n-explorer_explorer__${tool}`, agentId, ...input })
  }
  const lines = async (hasSurvey = false) => {
    const ui = await $.ui.mount({ ...BAND, props: { ...BAND.props, hasSurvey } })
    const first = (await ui.find({ type: 'Text', text: /usually/ }))?.text
    const second = (await ui.find({ type: 'Text', text: /^(Preparing|Pass|One pass|Switching)/ }))?.text
    await ui.unmount()
    return first === undefined ? null : [first, second]
  }
  const stopped = (agentId?: string) => $.turn.complete({ answer: 'done', ...(agentId && { agentId }) })
  return { calls, clock, say, lines, stopped }
}

test('a run in two passes, from start_run to finish', async ($, on) => {
  const { clock, say, lines } = setup($, on)
  expect(await lines()).toBe(null)

  await say('start_run', async () => {
    await clock.advance(8000)
    expect(await lines()).toEqual([run('0:08'), 'Preparing Salesforce: signing in and emptying the week, up to 3 min'])
    return STARTED
  }, { arguments: START })
  await say('checkpoint', 'checkpoint empty saved · pass 1 of 2 (en_US:en_US) · https://x.example\ntext')
  await say('checkpoint', 'checkpoint dialog saved · pass 1 of 2 (en_US:en_US) · https://x.example\ntext')
  await say('fill', 'filled')
  await clock.advance(126000) // the time goes on while the model thinks
  expect(await lines()).toEqual([run('2:14'), 'Pass 1 of 2: English · Filling in a field · Screens saved: 2'])

  await say('next_pass', async () => {
    expect(await lines()).toEqual([run('2:14'), 'Switching to fr:fr_CA: emptying the week again, up to 40 s'])
    return PASS_2
  })
  expect((await lines())?.[1]).toBe('Pass 2 of 2: fr:fr_CA · Reading the page · Screen 0 of about 2 · Problems: 0')
  await say('checkpoint', 'checkpoint empty saved · pass 2 of 2 (fr:fr_CA) · https://x.example\ntext')
  await say('report_finding', 'recorded (finding 1)\n[budget] tool calls 9/200')
  await say('click', 'clicked')
  expect(await lines()).toEqual([run('2:14'), 'Pass 2 of 2: fr:fr_CA · Clicking · Screen 1 of about 2 · Problems: 1'])

  await say('finish', 'run finished · status completed · 1 findings')
  expect(await lines()).toBe(null)
})

test('what the server refused is not counted', async ($, on) => {
  const { say, lines } = setup($, on)
  await say('start_run', STARTED, { arguments: START })
  await say('checkpoint', "refused: checkpoint 'empty' already exists in this pass; use another name")
  expect(await lines()).toEqual([run('0:00'), 'Pass 1 of 2: English · Saving the screen · Screens saved: 0'])
  await say('next_pass', PASS_2)
  await say('report_finding', 'invalid: title: too long. Correct the fields and call report_finding again.')
  await say('next_pass', 'refused: next_pass was already called')
  expect(await lines()).toEqual([run('0:00'), 'Pass 2 of 2: fr:fr_CA · Writing down a problem · Screen 0 · Problems: 0'])
})

test('a switch that failed says so, until the server names the pass', async ($, on) => {
  const { say, lines } = setup($, on)
  await say('start_run', STARTED, { arguments: START })
  await say('checkpoint', 'checkpoint empty saved · pass 1 of 2 (en_US:en_US) · https://x.example\ntext')
  await say('fill', 'filled')
  await say('next_pass', 'refused: the week could not be emptied')
  expect(await lines()).toEqual([run('0:00'), 'Switching to fr:fr_CA failed · Problems: 0'])
  await say('finish', async () => {
    expect(await lines()).toEqual([run('0:00'), 'Switching to fr:fr_CA failed · Writing the report · Problems: 0'])
    return 'error: x'
  })
  await say('checkpoint', 'checkpoint dialog saved · pass 1 of 2 (en_US:en_US) · https://x.example\ntext')
  expect(await lines()).toEqual([run('0:00'), 'Pass 1 of 2: English · Saving the screen · Screens saved: 2'])
  await say('next_pass', 'the browser shows <html lang="en-US"> but the pass runs in fr:fr_CA. Call finish and tell the user.')
  expect((await lines())?.[1]).toMatch(/^Switching to fr:fr_CA failed/)
  await say('checkpoint', 'checkpoint empty saved · pass 2 of 2 (fr:fr_CA) · https://x.example\ntext')
  expect(await lines()).toEqual([run('0:00'), 'Pass 2 of 2: fr:fr_CA · Saving the screen · Screen 1 of about 2 · Problems: 0'])
})

test('a second start_run the server refuses leaves the run that goes on', async ($, on) => {
  const { clock, say, lines, stopped } = setup($, on)
  const live = [run('1:05'), 'Pass 1 of 2: English · Clicking · Screens saved: 1']
  await say('start_run', STARTED, { arguments: START })
  await say('checkpoint', 'checkpoint empty saved · pass 1 of 2 (en_US:en_US) · https://x.example\ntext')
  await say('click', 'clicked')
  await clock.advance(60000)
  await say('start_run', 'error: --usecase is required\nUsage: /i18n-explore --usecase ID', { arguments: '' }, 'a2')
  await clock.advance(5000) // its time goes on
  expect(await lines()).toEqual(live)
  await say('start_run', async () => {
    await say('fill', 'filled') // the first agent works on meanwhile
    await stopped('a2') // the agent of the refused start ends before its answer comes
    return 'error: x\nUsage: y'
  }, { arguments: '' }, 'a2')
  expect(await lines()).toEqual([live[0], 'Pass 1 of 2: English · Filling in a field · Screens saved: 1'])
  await stopped('a1')
  expect(await lines()).toBe(null)
})

test('a run that ends while a second start is refused does not come back', async ($, on) => {
  const { say, lines, stopped } = setup($, on)
  const REFUSED = 'error: x\nUsage: y'
  for (const end of [() => say('finish', 'run finished · status completed'), () => stopped('a1')]) {
    await say('start_run', STARTED, { arguments: START })
    await say('start_run', async () => {
      await end()
      return REFUSED
    }, { arguments: '' }, 'a2')
    expect(await lines()).toBe(null)
  }
})

test('two starts at once: each answer goes to its own run', async ($, on) => {
  const { say, lines, stopped } = setup($, on)
  let second: Promise<unknown> | undefined
  let refuse = (_: string) => {}
  await say('start_run', async () => {
    await new Promise<void>(called => {
      second = say('start_run', () => new Promise<string>(answer => {
        refuse = answer
        called()
      }), { arguments: '--usecase UC-02 --lang fr' }, 'a2')
    })
    return STARTED
  }, { arguments: START })
  expect(await lines()).toEqual([run('0:00', 'UC-02'), 'Preparing Salesforce: signing in and emptying the week, up to 3 min'])
  refuse('error: x\nUsage: y')
  await second
  await stopped('a2')
  expect(await lines()).toEqual([run('0:00'), 'Pass 1 of 2: English · Reading the page · Screens saved: 0'])
})

test('a second run that starts takes the band; the first one no longer changes it', async ($, on) => {
  const { say, lines, stopped } = setup($, on)
  await say('start_run', STARTED, { arguments: START })
  await say('start_run', async () => {
    await say('click', 'error: no run in progress. Call start_run first.') // the server has ended the first run
    await stopped('a1')
    return STARTED
  }, { arguments: '--usecase UC-02 --lang de:de_DE' }, 'a2')
  expect(await lines()).toEqual([run('0:00', 'UC-02'), 'Pass 1 of 2: English · Reading the page · Screens saved: 0'])
  await say('click', 'error: no run in progress. Call start_run first.', {}, 'a2')
  expect(await lines()).toBe(null)
})

test('no band after a run that did not start', async ($, on) => {
  const { say, lines } = setup($, on)
  await say('start_run', 'error: --usecase is required\nUsage: /i18n-explore --usecase ID', { arguments: '' })
  expect(await lines()).toBe(null)
  // a start that failed after the server had ended the run before it
  await say('start_run', STARTED, { arguments: START })
  await say('start_run', 'error: the staff login has expired', { arguments: START })
  expect(await lines()).toBe(null)
})

test('the band goes when its agent stops without finish, not when another does', async ($, on) => {
  const { say, lines, stopped } = setup($, on)
  await say('start_run', STARTED, { arguments: START })
  await stopped('other')
  await stopped()
  expect((await lines())?.[1]).toMatch(/^Pass 1 of 2/)
  await stopped('a1')
  expect(await lines()).toBe(null)
})

test('a second run starts from zero; without --lang there is one pass', async ($, on) => {
  const { clock, say, lines } = setup($, on)
  await say('start_run', STARTED, { arguments: START })
  await say('report_finding', 'recorded (finding 1)')
  await clock.advance(60000)
  await say('start_run', async () => {
    expect(await lines()).toEqual([run('0:00', 'UC-02'), 'Preparing Salesforce: signing in'])
    return STARTED
  }, { arguments: '--headed\n--usecase\n"UC-02"' }, 'a2')
  expect(await lines(true)).toBe(null)
  await clock.advance(3000)
  expect(await lines()).toEqual([run('0:03', 'UC-02'), 'One pass · Reading the page · Problems: 0'])
})

test('one timer runs until finish or the agent stops', async ($, on) => {
  let ticks = 0
  on('state.set', (_: unknown, e: any, next: any) => {
    if (e.key === 'now') ticks++
    return next(e)
  })
  const { clock, say, stopped } = setup($, on)
  const advance = async (expected: number) => {
    ticks = 0
    await clock.advance(2000)
    expect(ticks).toBe(expected)
  }
  await say('start_run', STARTED, { arguments: START })
  await advance(2)
  await say('start_run', STARTED, { arguments: START }, 'a2')
  await advance(2)
  await say('finish', 'run finished', {}, 'a2')
  await advance(0)
  await say('start_run', STARTED, { arguments: START })
  await stopped('a1')
  await advance(0)
})

test('the calls and their results pass through unchanged', async ($, on) => {
  const { calls, say } = setup($, on)
  const target = { role: 'button', name: 'Save' }
  const answer = (text: string) => ({ result: { content: [{ type: 'text', text }] }, text })
  expect(await say('start_run', STARTED, { arguments: START })).toMatchObject(answer(STARTED))
  expect(await say('click', 'error: no such button', { target })).toMatchObject(answer('error: no such button'))
  expect(calls.length).toBe(2)
  expect(calls[0]).toMatchObject({ arguments: START, agentId: 'a1' })
  expect(calls[1]).toMatchObject({ target, agentId: 'a1' })
})

test('no call reaches the server twice, whatever fails', async ($, on) => {
  let failing = false // the band cannot store its state: its hook throws
  let refused = 0
  on('state.set', (_: unknown, e: any, next: any) => {
    if (!failing) return next(e)
    refused += 1
    return { deny: 'broken' }
  })
  const { calls, say } = setup($, on)
  await say('start_run', STARTED, { arguments: START })

  failing = true // before the call
  expect((await say('click', 'clicked')).text).toBe('clicked')
  expect(refused).toBe(1)
  failing = false
  expect((await say('fill', async () => {
    failing = true // after the call
    return 'filled'
  })).text).toBe('filled')
  expect(refused).toBe(2)
  failing = false
  await expect(say('press', () => Promise.reject(new Error('the server is gone')))).rejects.toThrow()

  expect(calls.map(c => c.tool.split('__').pop())).toEqual(['start_run', 'click', 'fill', 'press'])
})
