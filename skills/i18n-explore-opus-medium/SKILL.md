---
name: i18n-explore-opus-medium
description: Opus preset of /i18n-explore at effort medium. Explore Certinia PSA in Salesforce in English, then in a target language, on Claude Opus and report its localization problems in report.md. Opus uses a subscription's usage limits faster and takes longer.
argument-hint: <base-url> | --charter ID | --role ROLE [--start PATH] [--lang LANGUAGE:LOCALE] [--max-tool-calls N] [--max-screenshots N] [--max-minutes N] [--output-dir DIR] [--headed] [--viewport WIDTHxHEIGHT]
disable-model-invocation: true
context: fork
agent: certinia-i18n-explorer:explorer-opus-medium
---
Arguments for start_run: --preset opus-medium $ARGUMENTS
