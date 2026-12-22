---
name: i18n-explore-sonnet-high
description: Sonnet preset of /i18n-explore at effort high. Explore Certinia PSA in Salesforce in English, then in a target language, and report its localization problems in report.md. Finds a few more minor problems than the default and takes longer.
argument-hint: --usecase ID | --role ROLE [--lang LANGUAGE:LOCALE] [--max-tool-calls N] [--max-screenshots N] [--max-minutes N] [--output-dir DIR] [--headed] [--viewport WIDTHxHEIGHT]
disable-model-invocation: true
context: fork
agent: certinia-i18n-explorer:explorer-sonnet-high
---
Arguments for start_run: --preset sonnet-high $ARGUMENTS
