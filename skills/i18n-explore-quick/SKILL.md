---
name: i18n-explore-quick
description: Quick preset of /i18n-explore. Explore a bilingual English/French (fr-CA) website at a lower effort level, cheaper and faster but finding fewer problems, and report them in report.md.
argument-hint: <base-url> [--max-tool-calls N] [--max-screenshots N] [--max-minutes N] [--output-dir DIR] [--headed] [--viewport WIDTHxHEIGHT]
disable-model-invocation: true
context: fork
agent: certinia-i18n-explorer:explorer-quick
---
Arguments for start_run: --preset quick $ARGUMENTS
