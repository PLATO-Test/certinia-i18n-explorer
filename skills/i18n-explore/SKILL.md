---
name: i18n-explore
description: Explore a bilingual English/French (fr-CA) website in a browser and report its localization problems in report.md.
argument-hint: <base-url> [--max-tool-calls N] [--max-screenshots N] [--max-minutes N] [--output-dir DIR] [--headed] [--viewport WIDTHxHEIGHT]
disable-model-invocation: true
context: fork
agent: certinia-i18n-explorer:explorer
---
Arguments for start_run: $ARGUMENTS
