---
name: i18n-explore-quick
description: Quick preset of /i18n-explore. Explore Certinia PSA in Salesforce in English, then in a target language, at a lower effort level, cheaper and faster but finding fewer problems, and report them in report.md.
argument-hint: <base-url> | --charter ID | --role ROLE [--start PATH] [--lang LANGUAGE:LOCALE] [--max-tool-calls N] [--max-screenshots N] [--max-minutes N] [--output-dir DIR] [--headed] [--viewport WIDTHxHEIGHT]
disable-model-invocation: true
context: fork
agent: certinia-i18n-explorer:explorer-quick
---
Arguments for start_run: --preset quick $ARGUMENTS
